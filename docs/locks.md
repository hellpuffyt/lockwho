# The locks

lockwho uses the names from SQLite's documentation, with `WAL-` in front of those in the `-shm`
file. Positions come from the [file format](https://www.sqlite.org/fileformat2.html#the_lock_byte_page)
and the [WAL format](https://www.sqlite.org/walformat.html#wal_locks).

## Rollback journal (SQLite's default)

| Lock | Bytes in the database file | The holder | Who gets `database is locked` |
|---|---|---|---|
| `SHARED` | 1073741826 to 1073742335, shared | is reading | a writer, when it commits |
| `RESERVED` | 1073741825 | is in a write transaction | other writers |
| `PENDING` | 1073741824 | is waiting for readers so it can commit | new readers and other writers |
| `EXCLUSIVE` | 1073741826 to 1073742335, exclusive | has the whole database | everyone |

If you see `PENDING` together with `SHARED`, the `PENDING` process is the one that waits. The
`SHARED` processes hold it up.

## WAL mode

| Lock | Byte in the `-shm` file | The holder | Who gets `database is locked` |
|---|---|---|---|
| `WAL-WRITE` | 120 | is in a write transaction | other writers |
| `WAL-CHECKPOINT` | 121 | is copying the WAL into the database | other checkpoints |
| `WAL-RECOVER` | 122 | is rebuilding the WAL index after a crash | everyone |
| `WAL-READ` | 123 to 127, shared | is in a read transaction | a checkpoint that must empty the WAL |

A long `WAL-READ` also makes the WAL file grow, because it cannot be reset while that reader needs it.

`EXCLUSIVE` in WAL mode usually means `PRAGMA locking_mode=EXCLUSIVE`. That connection keeps the lock
until it closes, not only during a transaction.

`WAL-WRITE` together with `WAL-CHECKPOINT` in one process means a checkpoint of the kind `FULL`, `RESTART`
or `TRUNCATE`, not a write transaction. It blocks writers while it waits for readers. If a `WAL-READ`
process is listed too, that reader is probably the cause. (A program that writes and runs a separate
checkpoint in two threads looks the same.)

Every WAL connection, even an idle one, holds a shared lock on the database file and on byte 128 of
the `-shm` file. These do not block reads or writes. They do block `PRAGMA journal_mode=DELETE` and a
connection that uses `PRAGMA locking_mode=EXCLUSIVE`. lockwho lists such processes as idle connections, not
as holders.

## Common causes

- Slow work, such as a network call, inside a write transaction.
- A query whose rows were not all read, or a cursor that was not closed. Its read lock stays.
- A process that stopped in a debugger or was suspended while in a transaction.
- A database browser with changes that were not saved.
