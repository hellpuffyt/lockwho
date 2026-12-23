# JSON output

## One look

```sh
lockwho --json shop.db
```

One object on one line. Shown here on several lines:

```json
{
  "database": "shop.db",
  "journal": "wal",
  "locked": true,
  "holders": [
    {
      "pid": 50689,
      "command": "python worker.py shop.db 3",
      "locks": ["WAL-WRITE", "WAL-READ"],
      "blocks": ["checkpoints", "writes"]
    }
  ],
  "idle": []
}
```

| Field | Values |
|---|---|
| `journal` | `wal` or `rollback` |
| `pid` | a number, or `null` for one or more holders that the kernel does not name |
| `command` | the full command line, or `null` if it cannot be read |
| `locks` | names from [locks.md](locks.md), strongest first |
| `blocks` | any of `reads`, `writes`, `commits`, `checkpoints` |
| `idle` | other processes with an open WAL connection, each with `pid` and `command`. They block only a change of journal mode and exclusive locking mode |

## Watching

`lockwho --json --watch shop.db` prints one object per event: `seen`, `gone`, or `held` for a lock that
is still there when the watch ends. Two lines of a real run:

```json
{"event": "seen", "time": "2026-12-23T16:01:41.411+00:00", "pid": 50689, "command": "python worker.py shop.db 3", "lock": "WAL-WRITE"}
{"event": "gone", "time": "2026-12-23T16:01:44.413+00:00", "pid": 50689, "command": "python worker.py shop.db 3", "lock": "WAL-WRITE", "held_at_least_s": 2.899, "checks": 28}
```

`held_at_least_s` and `checks` are not in `seen` events.

Command lines can contain passwords. Look before you paste a report in public.
