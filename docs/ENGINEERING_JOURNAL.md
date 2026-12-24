# Engineering journal

Decisions, rejected approaches and evidence for version 0.1.0, 23 December 2026.

## 1. Is there room for this tool?

Searched on the day the work started: GitHub repositories and code, PyPI, npm, crates.io and the web.

- SQLite's `tool/getlock.c` was read in full. It does the core step: `F_GETLK` on the lock bytes of the
  database and `-shm` files. It runs once, prints a process ID without a command line, and names one
  holder for each lock. In rollback mode it stops at the first lock it finds, so a waiting writer hides
  the readers it waits for. SQLite's `showlocks.c` prints raw byte ranges.
- HogWatch's README describes a file inspector that lists processes with a file open. sqlite-wal-doctor
  checks a database and its settings.
- A code search for `F_GETLK` with the WAL lock names found probes inside other projects, among them a
  benchmark monitor in lcm-x that watches the WAL write byte. None of them is packaged for others.
- No package named `lockwho` was on PyPI, npm or crates.io.

Result: continue with a narrow claim. New here are all holders, their command lines, SQLite's lock names,
and watching over time, in one command for Linux and macOS.

## 2. First proof, before any tool code

A throwaway script started three processes, each with one SQLite connection, and asked the kernel
from a fourth. Done on macOS with SQLite 3.55.0 (Homebrew Python) and Apple's `/usr/bin/sqlite3` 3.54.0,
and on Linux 6.8 (Alpine 3.20 in a container, overlayfs and tmpfs). The locks were the same in all of them.
Shortened macOS output, rollback journal, a commit that two readers block:

```text
31217 commit -> ERR database is locked
PENDING  first (31217, 'W', 1073741824, 2)    each [31217]
RESERVED first (31217, 'W', 1073741824, 2)    each [31217]
SHARED   first (31217, 'R', 1073741826, 510)  each [31217, 31218, 31219]
```

`first` is what plain `F_GETLK` says, `each` is what asking about every process says. Plain `F_GETLK` names
only the writer, which is the one waiting. WAL mode, one writer:

```text
31226 begin immediate -> ERR database is locked
SHARED first (31225, 'R', 1073741826, 510)
WRITE  first (31225, 'W', 120, 1)
READ1  first (31225, 'R', 124, 1)
DMS    first (31225, 'R', 128, 1)
```

After that writer commits, SHARED and DMS stay. So a tool that reports every lock would call each idle WAL
connection a culprit. They are listed apart, as idle (see section 6).

## 3. Decisions

| Question | Decision |
|---|---|
| Find the other holders on macOS | `F_GETLKPID` for every process ID. Listing only processes with the file open was tried first, but it depends on being allowed to inspect them |
| Find the other holders on Linux | `/proc/locks`, plus `/proc/<pid>/fdinfo` for locks without a process ID and for file systems with another device number |
| Start time of a lock | The kernel does not keep it. One look prints no duration. A watch prints a lower limit |
| Open the database with SQLite to learn the journal mode | Rejected. It would take locks and could start a recovery. One byte of the header has the answer |
| A lock whose holder is unknown | Reported as unknown. Naming a process that only has the file open would be a guess |
| Offer to stop the holder | Rejected. A killed writer can lose work, and the person can use the process ID |
| A Python wrapper that records the SQL statement | Left out of this version |

## 4. Tests

Each test uses real processes. SQLite's own answer decides what is right: a second process gets
`database is locked`, lockwho names a holder, and the error goes away when that holder lets go.

macOS, 29 tests, with Python 3.10.21, 3.12.14 and 3.14.7:

```text
29 passed in 4.17s
29 passed in 4.26s
29 passed in 4.98s
```

Linux 6.8, Alpine 3.20 container, Python 3.12.13. Root can read every file, so the test for an unreadable
file is skipped there:

```text
overlayfs, root     28 passed, 1 skipped in 4.05s
tmpfs, root         28 passed, 1 skipped in 3.87s
overlayfs, nobody   29 passed in 4.09s
```

Do the tests notice broken code? Four deliberate faults were put in, one at a time:

| Fault | Result |
|---|---|
| Report only the first holder | 2 failed |
| Report the SHARED lock of idle WAL connections | 5 failed |
| Add 5 seconds to a duration | 3 failed |
| Leave out a second kind of query | 0 failed. The query had no use there and was removed. It came back later for one purpose: to skip shared locks on a WAL database file, which saves asking about every process |

Time for one look on an Apple silicon Mac, mean of 100: 3.3 ms with a lock held, 0.1 ms without. In that
container with only a few processes, 0.3 ms with a lock held. A Linux machine with many processes will need longer,
which was not measured.

## 5. Found on the way

- `NO_COLOR` was honoured even when set to an empty string. Its definition says it must not be empty.
- When the last WAL connection closes, SQLite deletes the `-shm` file. A watch that looks in that moment
  must take this as "no lock", not as an error.
- A failed `SQLITE_BUSY_SNAPSHOT` write leaves only the lock of the process that failed. lockwho lists that
  process as a reader. There is a test for this, and `docs/limits.md` says what it means.
- The computer went to sleep during one watch. The duration stayed at 2.9 s while the clock moved ten
  minutes, because the timer stops during sleep. "At least" is still true.

## 6. Independent review

Somebody who did not write the code tried to break it. Each finding was reproduced and then fixed, with a test
where code changed:

- Idle WAL connections were said to be harmless. They block `PRAGMA journal_mode=DELETE`, while lockwho said
  "no lock held". Now they are listed as idle.
- A lock without a process ID was dropped if a named process held the same kind of lock. So an unnamed reader
  could be hidden by a normal one. Now it is dropped only if `fdinfo` gave its owner.
- A blocking checkpoint was called a write transaction. Now it has its own text.
- Two odd inputs crashed Python with exit code 1, which means "locked". Every failure now ends with 2.
- `--for` could run for a whole extra interval. The last wait is now cut short, with one more look at the end.
- A watch lost its results when the database file disappeared. Now it prints them and ends with 2.

Results after these changes. The numbers in section 4 are from before them.

```text
macOS, Python 3.10.21   35 passed in 6.56s
macOS, Python 3.12.14   35 passed in 6.60s
macOS, Python 3.14.7    35 passed in 7.42s
Linux, Alpine 3.20      35 passed as an ordinary user, 34 passed and 1 skipped as root (tmpfs)
```

The reviewer's random test was run again on macOS: four connections run random statements, and after each one
the answer of lockwho is compared with what SQLite lets a fifth connection do. 480 steps, no difference. In 42
cases every named process was told to roll back, and each time the database was free afterwards.
