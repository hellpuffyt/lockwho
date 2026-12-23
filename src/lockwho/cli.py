"""Command line: one look, or a watch that times each lock."""

import argparse
import io
import json
import os
import signal
import sys
import time
import traceback
from datetime import datetime
from typing import Any, NamedTuple

if sys.platform not in ("linux", "darwin"):
    sys.exit("lockwho: only Linux and macOS are supported")

from lockwho import __version__
from lockwho.kernel import command_line
from lockwho.sqlite import MEANING, DatabaseError, connections, describe, look

RED, YELLOW, GREEN, DIM = "31;1", "33;1", "32", "2"
STRONG = {"EXCLUSIVE", "PENDING", "RESERVED", "WAL-RECOVER", "WAL-WRITE"}
UNKNOWN = "the kernel does not say which process, or how many (see docs/limits.md)"


class Hold(NamedTuple):
    command: str | None
    first: float
    last: float
    checks: int

    @property
    def seconds(self) -> float:
        """From the end of the first look that saw it to the start of the last one: never too long."""
        return round(max(self.last - self.first, 0), 3)


def paint(text: str, code: str) -> str:
    return f"\x1b[{code}m{text}\x1b[0m" if sys.stdout.isatty() and not os.environ.get("NO_COLOR") else text


def printable(text: str) -> str:
    """File names and command lines are untrusted: keep their control codes from the terminal."""
    return "".join(c if c.isprintable() else "?" for c in text)


def lock_label(name: str) -> str:
    return paint(f"{name:<14}", RED if name in STRONG else YELLOW)


def process_label(pid: int | None, command: str | None) -> str:
    if pid is None:
        return UNKNOWN
    shown = printable(command or "(command line not available)")
    return f"pid {pid}  {shown if len(shown) <= 160 else shown[:159] + '…'}"


def one_look(path: str, as_json: bool) -> int:
    snapshot = look(path)
    idle = sorted(connections(path) - snapshot.holders.keys(), key=lambda pid: pid or 0)
    commands = {pid: command_line(pid) if pid else None for pid in [*snapshot.holders, *idle]}
    if as_json:
        holders = [
            {
                "pid": pid,
                "command": commands[pid],
                "locks": names,
                "blocks": sorted({kind for name in names for kind in MEANING[name][1]}),
            }
            for pid, names in snapshot.holders.items()
        ]
        mode = "wal" if snapshot.wal else "rollback"
        report = {"database": path, "journal": mode, "locked": bool(holders), "holders": holders}
        report["idle"] = [{"pid": pid, "command": commands[pid]} for pid in idle]
        print(json.dumps(report))
        return int(bool(holders))

    mode = "WAL" if snapshot.wal else "rollback journal"
    if not snapshot.holders:
        print(f"{printable(path)} ({mode}): {paint('no transaction holds a lock right now', GREEN)}")
        print("If the error comes and goes, run `lockwho --watch` and repeat what failed.")
        if idle:
            print(
                "\nIdle WAL connections. They block only a change of journal mode and exclusive locking mode:"
            )
            for pid in idle:
                print(f"  {process_label(pid, commands[pid])}")
        return 0
    count = len(snapshot.holders)
    least = "at least " if None in snapshot.holders else ""
    summary = f"locked by {least}{count} process" + "es" * (count > 1)
    print(f"{printable(path)} ({mode}): {paint(summary, RED)}\n")
    for pid, names in snapshot.holders.items():
        print(f"  {lock_label(names[0])}  {process_label(pid, commands[pid])}")
        print(f"  {'':<14}  {paint(describe(names), DIM)}")
    return 1


def watch(path: str, as_json: bool, interval: float, duration: float | None) -> int:
    def say(event: str, pid: int | None, name: str, hold: Hold) -> None:
        if as_json:
            record: dict[str, Any] = {
                "event": event,
                "time": datetime.now().astimezone().isoformat(timespec="milliseconds"),
                "pid": pid,
                "command": hold.command,
                "lock": name,
            }
            if event != "seen":
                record |= {"held_at_least_s": hold.seconds, "checks": hold.checks}
            print(json.dumps(record), flush=True)
            return
        now = f"{datetime.now():%H:%M:%S.%f}"[:-5]
        if event == "seen":
            tail = process_label(pid, hold.command)
        else:
            still = "" if event == "gone" else "still held at the last look, "
            who = f"pid {pid}" if pid else "unknown process"
            tail = f"{who}  {still}held at least {hold.seconds:.1f} s"
        print(f"{paint(now, DIM)}  {event}  {lock_label(name)}  {tail}", flush=True)

    wal = look(path).wal  # fail before the heading if the file cannot be examined
    if not as_json:
        print(f"Watching {printable(path)} every {interval:g} s. Press Ctrl-C to stop.", flush=True)
    active: dict[tuple[int | None, str], Hold] = {}
    seen_any = False
    failure = None
    deadline = time.monotonic() + (duration or float("inf"))
    signal.signal(signal.SIGTERM, signal.default_int_handler)  # report what is still held, then stop
    try:
        while True:
            asked = time.monotonic()
            current = {(pid, name) for pid, names in look(path).holders.items() for name in names}
            answered = time.monotonic()
            for key in [key for key in active if key not in current]:
                say("gone", *key, active.pop(key))
            for key in sorted(current, key=lambda key: list(MEANING).index(key[1])):
                if hold := active.get(key):
                    active[key] = hold._replace(last=asked, checks=hold.checks + 1)
                else:
                    active[key] = Hold(command_line(key[0]) if key[0] else None, answered, answered, 1)
                    seen_any = True
                    say("seen", *key, active[key])
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            time.sleep(min(interval, remaining))
    except KeyboardInterrupt:
        pass
    except DatabaseError as error:  # the file went away: report what was seen, then fail
        failure = error
    for key, hold in active.items():
        say("held", *key, hold)
    if not as_json and not seen_any:
        print("No lock was seen. A lock shorter than the interval can be missed.")
        if wal:
            print("Idle WAL connections are not watched. Run lockwho without --watch to list them.")
    if failure:
        raise failure
    return int(seen_any)


def positive(text: str) -> float:
    value = float(text)
    if not 0 < value <= 1e6:
        raise argparse.ArgumentTypeError("must be more than 0 and at most 1000000 seconds")
    return value


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="lockwho",
        description="Name the process that holds a SQLite lock. Reads only: takes no lock, stops no process.",
        epilog="Exit codes: 0 no lock seen, 1 a lock was seen, 2 the question could not be answered.",
    )
    parser.add_argument("database", help="path to the SQLite database file")
    parser.add_argument("--json", action="store_true", help="print JSON (one object per line with --watch)")
    parser.add_argument("--watch", action="store_true", help="keep looking and time each lock until Ctrl-C")
    parser.add_argument("--for", dest="duration", type=positive, metavar="SECONDS", help="watch this long")
    parser.add_argument(
        "--interval", type=positive, default=0.1, metavar="SECONDS", help="time between looks (default 0.1)"
    )
    parser.add_argument("--version", action="version", version=f"lockwho {__version__}")
    options = parser.parse_args()
    if isinstance(sys.stdout, io.TextIOWrapper):  # a file name may not fit the terminal's encoding
        sys.stdout.reconfigure(errors="backslashreplace")
    try:
        if options.watch or options.duration:
            return watch(options.database, options.json, options.interval, options.duration)
        return one_look(options.database, options.json)
    except (DatabaseError, OSError) as error:
        print(f"lockwho: {printable(str(error))}", file=sys.stderr)
        return 2
    except Exception:  # Python would exit with 1, which means "locked" here
        traceback.print_exc()
        return 2
