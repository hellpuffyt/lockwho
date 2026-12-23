# Limits

## "No transaction holds a lock right now", but the app fails

- **The app changes the journal mode or uses exclusive locking mode.** Any other open WAL connection blocks
  that, even an idle one. One look lists these connections, and the exit code is still 0. `--watch` does
  not list them.
- **The database was opened through a hard link.** SQLite names the `-shm` file after the path it was given, so
  in WAL mode you must give lockwho the same path as the app.
- **The lock was short.** Run `lockwho --watch` with a small `--interval` and repeat what failed.
- **The transaction read first and wrote later.** In WAL mode, if another process writes in between,
  the write fails at once with `database is locked` and no timeout helps
  ([SQLITE_BUSY_SNAPSHOT](https://www.sqlite.org/rescode.html#busy_snapshot)). Nobody holds a lock
  against it. If its transaction is still open, lockwho lists the *failing* process as `WAL-READ`.
  Start such a transaction with `BEGIN IMMEDIATE`.
- **The message is `database table is locked`.** That is a different error, about connections or
  statements inside one process. It is not a file lock.

## A process is missing or has no name

- **Containers and virtual machines.** Linux does not give the ID of a process outside your own
  process namespace. Run lockwho in the same container as the app, or on the host. On macOS, a
  process inside a Linux virtual machine is not visible.
- **Open-file-description locks.** They belong to no process. Some programs move SQLite
  onto them, for example [oh-my-pi](https://github.com/can1357/oh-my-pi/blob/main/crates/natives/src/held_files/mod.rs)
  on Linux. On Linux
  lockwho finds the holder through `/proc/<pid>/fdinfo`, which you can read for your own processes,
  or all with `sudo`. On macOS the lock is reported without a process, and one such line can stand for several holders. If a
  normal lock of the same kind is there too, macOS may report only that one. `lsof shop.db` then shows who
  has the file open.
- **Another user's process on Linux.** On some file systems, such as btrfs, `/proc/locks` can show
  another device number than the file has. Several readers of another user can then be reported as one.
  Use `sudo`.
- **Network file systems.** The process ID can belong to another machine.
- **Other lock methods.** SQLite can be opened with `unix-dotfile`, `unix-none` or a custom VFS. Their
  locks are not visible here. Encrypted databases are refused, because their header cannot be read.

## Accuracy

- One look asks about several bytes, one after the other. A lock that changes in that moment can show
  a mix of before and after.
- `held at least` runs from the end of the first look that saw the lock to the start of the last one,
  so it never claims too much, unless the lock was released and taken again between two looks. Time
  while the computer sleeps may not count.

## Do not import it into your app

Closing *any* handle to a database file drops all POSIX locks that the same process has on it, which
[can corrupt the database](https://www.sqlite.org/howtocorrupt.html). The command runs in its own
process, so it is safe. Calling its functions inside a process that has the database open is not. To
use it from a program, run the command with `--json`.
