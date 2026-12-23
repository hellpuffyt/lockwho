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
      "pid": 77452,
      "command": "python worker.py shop.db",
      "locks": ["WAL-WRITE", "WAL-READ"],
      "blocks": ["checkpoints", "writes"]
    }
  ]
}
```

| Field | Values |
|---|---|
| `journal` | `wal` or `rollback` |
| `pid` | a number, or `null` if the kernel does not say |
| `command` | the full command line, or `null` if it cannot be read |
| `locks` | names from [locks.md](locks.md), strongest first |
| `blocks` | any of `reads`, `writes`, `commits`, `checkpoints` |

## Watching

`lockwho --json --watch shop.db` prints one object per event: `seen`, `gone`, or `held` for a lock that
is still there when the watch ends.

```json
{"event": "gone", "time": "2026-12-23T18:18:48.747+00:00", "pid": 77465, "command": "python worker.py shop.db 3 wal", "lock": "WAL-WRITE", "held_at_least_s": 2.9, "checks": 27}
```

`held_at_least_s` and `checks` are not in `seen` events.

Command lines can contain passwords. Look before you paste a report in public.
