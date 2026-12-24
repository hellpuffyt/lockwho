# Changelog

## 0.1.0 (24 December 2026)

First version.

- Names every process that holds a SQLite lock, in rollback-journal and WAL mode, on macOS and Linux.
- Lists idle WAL connections, which block a change of journal mode.
- `--watch` and `--for` time each lock.
- `--json` for scripts. Exit codes 0, 1 and 2.
