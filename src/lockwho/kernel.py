"""Ask the kernel who holds byte-range locks on a file. Nothing here takes a lock.

Never call this from a process that has the database open: closing any descriptor of a file drops
every POSIX lock that process has on it (https://www.sqlite.org/howtocorrupt.html, section 2.2).
"""

import ctypes
import fcntl
import os
import struct
import subprocess
import sys
from collections.abc import Iterator, Sequence
from typing import NamedTuple

MACOS = sys.platform == "darwin"
F_GETLKPID = 66  # <sys/fcntl.h> on macOS: like F_GETLK, but only for the process in l_pid
# struct flock on 64-bit systems. macOS: start, len, pid, type, whence. Linux: type, whence, start, len, pid.
FLOCK = "qqihh" if MACOS else "hhqqi4x"


class Lock(NamedTuple):
    pid: int | None  # None: the kernel reports a lock but not whose it is
    exclusive: bool
    start: int
    end: int  # last byte, inclusive
    ofd: bool = False  # belongs to an open file description, so the kernel gives no process ID

    def covers(self, start: int, length: int) -> bool:
        return self.start < start + length and start <= self.end


def _query(fd: int, start: int, length: int, kind: int, pid: int = 0) -> Lock | None:
    """Return one lock that would stop us from taking a lock of this kind, without taking it."""
    if MACOS:
        request = struct.pack(FLOCK, start, length, pid, kind, os.SEEK_SET)
        reply = fcntl.fcntl(fd, F_GETLKPID if pid else fcntl.F_GETLK, request)
        found_start, found_length, owner, found, _ = struct.unpack(FLOCK, reply)
    else:
        request = struct.pack(FLOCK, kind, os.SEEK_SET, start, length, 0)
        found, _, found_start, found_length, owner = struct.unpack(
            FLOCK, fcntl.fcntl(fd, fcntl.F_GETLK, request)
        )
    if found == fcntl.F_UNLCK:
        return None
    end = found_start + found_length - 1 if found_length else sys.maxsize
    return Lock(owner if owner > 0 else None, found == fcntl.F_WRLCK, found_start, end)


def locks_on(path: str, regions: Sequence[tuple[int, int]], shared: bool = True) -> list[Lock]:
    """List the locks that touch the given (start, length) regions of a file, with or without shared ones."""
    kind = fcntl.F_WRLCK if shared else fcntl.F_RDLCK  # a read lock conflicts with exclusive locks only
    fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC)
    try:
        first = [lock for region in regions if (lock := _query(fd, *region, kind))]
        if not first:
            return []
        found = {*first, *(_all_macos(fd, regions, kind) if MACOS else _all_linux(os.fstat(fd)))}
    finally:
        os.close(fd)
    # An unnamed lock is explained only by an OFD lock whose holder fdinfo gave us, never by a normal lock.
    owned = [lock for lock in found if lock.ofd and lock.pid]
    return [
        lock
        for lock in found
        if (shared or lock.exclusive)
        and any(lock.covers(*region) for region in regions)
        and (lock.pid or not any(o.exclusive == lock.exclusive and o.covers(lock.start, 1) for o in owned))
    ]


def _all_macos(fd: int, regions: Sequence[tuple[int, int]], kind: int) -> Iterator[Lock]:
    libc = ctypes.CDLL(None, use_errno=True)
    buffer = (ctypes.c_int * (libc.proc_listallpids(None, 0) + 512))()
    count = libc.proc_listallpids(buffer, ctypes.sizeof(buffer))
    for pid in buffer[: max(count, 0)]:
        if pid > 0:
            for region in regions:
                if lock := _query(fd, *region, kind, pid):
                    yield lock._replace(pid=pid)


def _all_linux(info: os.stat_result) -> Iterator[Lock]:
    device = f"{os.major(info.st_dev):02x}:{os.minor(info.st_dev):02x}:{info.st_ino}"
    with open("/proc/locks", encoding="ascii") as table:
        for line in table:
            if lock := parse_proc_lock(line, device):
                yield lock
    # fdinfo also covers file systems whose device number differs in /proc/locks (btrfs, overlayfs) and
    # open-file-description locks, which carry no process ID. It is readable for your own processes only.
    for name in filter(str.isdigit, os.listdir("/proc")):
        try:
            descriptors = os.listdir(f"/proc/{name}/fd")
        except OSError:
            continue
        for descriptor in descriptors:
            try:
                target = os.stat(f"/proc/{name}/fd/{descriptor}")
                if (target.st_dev, target.st_ino) != (info.st_dev, info.st_ino):
                    continue
                with open(f"/proc/{name}/fdinfo/{descriptor}", encoding="ascii") as details:
                    lines = details.readlines()
            except OSError:
                continue
            for line in lines:
                if line.startswith("lock:") and (lock := parse_proc_lock(line[5:])):
                    yield lock._replace(pid=int(name))


def parse_proc_lock(line: str, device: str | None = None) -> Lock | None:
    """Read one line such as `1: POSIX  ADVISORY  WRITE 812 fe:01:2049 120 120`."""
    fields = line.split()
    if len(fields) != 8 or fields[1] not in ("POSIX", "OFDLCK"):  # 9 fields: `->` marks a waiting process
        return None
    _, kind, _, mode, pid, file, start, end = fields
    if device and file != device:
        return None
    last = sys.maxsize if end == "EOF" else int(end)
    return Lock(int(pid) if int(pid) > 0 else None, mode == "WRITE", int(start), last, kind == "OFDLCK")


def command_line(pid: int) -> str | None:
    """Return the command line, or None if the process is gone or may not be read."""
    if MACOS:
        reply = subprocess.run(  # noqa: S603
            ["/bin/ps", "-ww", "-o", "command=", "-p", str(pid)], capture_output=True, check=False
        )
        text = reply.stdout.decode(errors="replace").strip()
    else:
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as file:
                text = file.read().replace(b"\0", b" ").decode(errors="replace").strip()
        except OSError:
            return None
    return text or None
