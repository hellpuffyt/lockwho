# lockwho

Your app says `database is locked`, and SQLite does not say who has the lock.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/writer-dark.png">
  <img src="docs/images/writer-light.png" width="677" alt="An INSERT fails with: database is locked. Then lockwho shop.db prints: locked by 1 process, WAL-WRITE, pid 1871, python worker.py shop.db, in a write transaction; blocks other writers, not readers.">
</picture>

lockwho names the process holding your SQLite lock, what kind of lock it is and, while it watches,
how long it has been seen holding it. SQLite's own
[getlock.c](https://www.sqlite.org/src/file/tool/getlock.c) does a one-time version of this if you
compile it.

It only asks the kernel. It takes no lock, writes nothing and never stops a process.

## Install

You need Python 3.10 or later on macOS or 64-bit Linux. There are no other dependencies. The package
is not on PyPI.

```sh
git clone https://github.com/hellpuffyt/lockwho.git
cd lockwho
python3 -m venv .venv
. .venv/bin/activate
pip install .
```

## 60-second example

This starts a worker that does slow work inside a write transaction, then asks who has the lock:

```sh
python examples/worker.py shop.db 20 &
sleep 1
lockwho shop.db
```

To catch a lock that comes and goes, watch the file and repeat what failed:

```sh
lockwho --watch shop.db
```

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/watch-dark.png">
  <img src="docs/images/watch-light.png" width="635" alt="lockwho --watch --for 4 shop.db prints when a WAL-WRITE and a WAL-READ lock of pid 1926, python worker.py, were seen, and three seconds later that both are gone, held at least 2.9 s.">
</picture>

The holder is not always a writer. Without WAL, a commit has to wait for every reader, so lockwho
lists all of them:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/readers-dark.png">
  <img src="docs/images/readers-light.png" width="592" alt="An INSERT fails with: database is locked. lockwho shop.db prints: rollback journal, locked by 2 processes, both SHARED, both python report.py shop.db, reading; no writer can commit until it finishes.">
</picture>

| Option | Meaning |
|---|---|
| `--json` | One JSON object, or one per line with `--watch`. See [docs/json.md](docs/json.md). |
| `--watch` | Keep looking until Ctrl-C, and time each lock. |
| `--for SECONDS` | Watch this long, then stop. |
| `--interval SECONDS` | Time between looks. The default is 0.1. |

| Exit code | Meaning |
|---|---|
| 0 | No transaction was seen holding a lock. There can still be idle WAL connections. |
| 1 | At least one lock was seen. |
| 2 | The question could not be answered: no such file, not a SQLite database, no permission. |

## How it works

SQLite locks single bytes of the database file, and of the `-shm` file in WAL mode. The kernel knows
which process holds each one. lockwho asks with `fcntl(F_GETLK)`, which reports a lock without taking
it. That call names one holder only, so lockwho then collects the rest: on macOS it asks about each
process in turn (`F_GETLKPID`), and on Linux it reads `/proc/locks` and `/proc/<pid>/fdinfo`. Then
it translates byte positions into SQLite's lock names. [docs/locks.md](docs/locks.md) explains each.

An idle WAL connection also holds two locks. They do not block reads or writes, so it is not reported as
a holder. They do block a change of journal mode and `PRAGMA locking_mode=EXCLUSIVE`, so one look lists
idle connections separately when nothing else holds a lock.

The full command line of each process is printed. It can contain passwords or private paths: look before
you share the output.

## What it does not do

- **It cannot see the past.** The kernel keeps no start time. One look gives no duration. A watch
  gives "at least" the time between the first and last look that saw the lock.
- **It can miss short locks**, and it cannot tell one long hold from a release and a new lock
  between two looks.
- **It names a process, not a thread, connection or SQL statement.**
- **It may not see across containers, virtual machines and network drives.** The holder there can be
  unnamed or missing.
- **"No transaction holds a lock" does not mean "no problem".** One cause of the error leaves no lock to find: a WAL
  transaction that reads first and writes later (`SQLITE_BUSY_SNAPSHOT`).

[docs/limits.md](docs/limits.md) has the details and what to do in each case.

## Comparison with neighbours

Checked on 23 December 2026.

| Tool | What it does | Difference |
|---|---|---|
| SQLite's [getlock.c](https://www.sqlite.org/src/file/tool/getlock.c) | Prints the lock type and process ID, once | You compile it from source. It gives a number, not a command line, and one holder for each lock, so it shows one of several readers. |
| SQLite's [showlocks.c](https://www.sqlite.org/src/file/tool/showlocks.c) | Prints byte ranges and process IDs, once | You compile it, and translate byte positions yourself. |
| [lslocks](https://man7.org/linux/man-pages/man8/lslocks.8.html) | Lists file locks and their processes on Linux | Shows byte ranges, not SQLite's locks. |
| `lsof`, `fuser`, [HogWatch](https://github.com/TheLastSheep/hogwatch) | List processes that have a file open | A process can have the database open and hold no lock. |
| [sqlite-wal-doctor](https://github.com/agentscope-ai-java/sqlite-wal-doctor) | Checks a database file and its settings for lock and WAL risks | Does not name a process. Useful after lockwho, to prevent the next one. |

Some projects carry a probe of their own, for example the benchmark monitor in
[lcm-x](https://github.com/electricsheephq/lcm-x/blob/main/bench/instruments/busy_bar/monitor.py). These are not
packaged for others.

## Tests

```sh
pip install -e '.[dev]'
pytest
```

The tests start real processes with real SQLite connections. A case counts as locked only if SQLite
itself answers `database is locked`, and the error has to go away when the named process lets go.
CI runs them on Linux and macOS.

## Licence

[MIT](LICENSE)
