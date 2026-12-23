"""Turn byte-range locks into the locks SQLite's own documentation names.

Byte positions: https://www.sqlite.org/fileformat2.html#the_lock_byte_page and
https://www.sqlite.org/walformat.html#wal_locks
"""

import os
import stat
from typing import NamedTuple

from lockwho.kernel import Lock, locks_on

PENDING, RESERVED, SHARED = (0x40000000, 1), (0x40000001, 1), (0x40000002, 510)
WAL_WRITE, WAL_CHECKPOINT, WAL_RECOVER, WAL_READ = (120, 1), (121, 1), (122, 1), (123, 5)

# Strongest first. Each lock: what its holder is doing, and what it blocks.
MEANING = {
    "EXCLUSIVE": ("has the whole database; blocks every reader and writer", ["reads", "writes"]),
    "PENDING": (
        "waiting for readers so it can commit; blocks new readers and writers",
        ["reads", "writes"],
    ),
    "RESERVED": ("in a write transaction; blocks other writers, not readers", ["writes"]),
    "SHARED": ("reading; no writer can commit until it finishes", ["commits"]),
    "WAL-RECOVER": ("rebuilding the WAL index; blocks every reader and writer", ["reads", "writes"]),
    "WAL-WRITE": ("in a write transaction; blocks other writers, not readers", ["writes"]),
    "WAL-CHECKPOINT": ("running a checkpoint; blocks other checkpoints", ["checkpoints"]),
    "WAL-READ": (
        "reading; blocks a checkpoint that must empty the WAL, not writers",
        ["checkpoints"],
    ),
}
# A FULL, RESTART or TRUNCATE checkpoint takes the write lock too, and then waits for readers.
BLOCKING_CHECKPOINT = "running a blocking checkpoint; blocks writers, waits for readers"


class DatabaseError(Exception):
    """The file cannot be examined."""


class Snapshot(NamedTuple):
    wal: bool
    holders: dict[int | None, list[str]]  # process ID -> lock names, strongest first


def journal_is_wal(path: str) -> bool:
    try:
        if not stat.S_ISREG(os.stat(path).st_mode):
            raise DatabaseError(f"{path} is not a regular file")
        with open(path, "rb") as file:
            header = file.read(100)
    except OSError as error:
        raise DatabaseError(f"cannot read {path}: {error.strerror}") from error
    # An empty file is a valid new database, and stays empty until the first commit.
    if header and not header.startswith(b"SQLite format 3\0"):
        raise DatabaseError(f"{path} is not a SQLite database, or it is encrypted")
    return len(header) > 18 and header[18] == 2


def shm_locks(path: str) -> list[Lock]:
    try:
        return locks_on(path, [WAL_WRITE, WAL_CHECKPOINT, WAL_RECOVER, WAL_READ])
    except FileNotFoundError:  # the last connection to close deletes this file
        return []


def describe(names: list[str]) -> str:
    """Say what the holder of these locks is doing."""
    if {"WAL-WRITE", "WAL-CHECKPOINT"} <= set(names):
        return BLOCKING_CHECKPOINT
    return MEANING[names[0]][0]


def connections(path: str) -> set[int | None]:
    """Processes with an open WAL connection, idle ones included. Each keeps a lock on the database file."""
    path = os.path.realpath(path)
    try:
        return {lock.pid for lock in locks_on(path, [SHARED])} if journal_is_wal(path) else set()
    except OSError as error:
        raise DatabaseError(f"cannot read the locks of {path}: {error.strerror}") from error


def look(path: str) -> Snapshot:
    """Report who holds which SQLite lock at this moment."""
    path = os.path.realpath(path)  # SQLite puts -shm next to the file a symbolic link points to
    wal = journal_is_wal(path)
    found: set[tuple[int | None, str]] = set()
    try:
        # Every WAL connection keeps SHARED, even when idle: see connections().
        for lock in locks_on(path, [PENDING, RESERVED, SHARED], shared=not wal):
            if lock.exclusive and lock.covers(*SHARED):
                found.add((lock.pid, "EXCLUSIVE"))
            elif lock.exclusive:
                found |= {
                    (lock.pid, name)
                    for name, region in (("PENDING", PENDING), ("RESERVED", RESERVED))
                    if lock.covers(*region)
                }
            elif lock.covers(*SHARED):
                found.add((lock.pid, "SHARED"))
        for lock in shm_locks(path + "-shm") if wal else []:
            if lock.exclusive:
                found |= {
                    (lock.pid, name)
                    for name, region in (
                        ("WAL-WRITE", WAL_WRITE),
                        ("WAL-CHECKPOINT", WAL_CHECKPOINT),
                        ("WAL-RECOVER", WAL_RECOVER),
                    )
                    if lock.covers(*region)
                }
            elif lock.covers(*WAL_READ):
                found.add((lock.pid, "WAL-READ"))
    except OSError as error:
        raise DatabaseError(f"cannot read the locks of {path}: {error.strerror}") from error

    rank = list(MEANING)
    holders: dict[int | None, list[str]] = {}
    for pid, name in sorted(found, key=lambda item: (rank.index(item[1]), item[0] or 0)):
        holders.setdefault(pid, []).append(name)
    for names in holders.values():
        if "EXCLUSIVE" in names:  # one lock over the whole range, not three
            names[:] = ["EXCLUSIVE"]
    return Snapshot(wal, holders)
