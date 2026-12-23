# Contributing

A useful bug report has the output of `lockwho --json`, the journal mode, your system and how SQLite was
opened. Remove private paths and passwords from command lines first.

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install -e '.[dev]'
ruff check . && ruff format --check .
mypy
pytest
```

- A change to what is reported needs a test with real processes, where SQLite's own error shows what is
  right. See `tests/test_locks.py`.
- lockwho must never take a lock, write to a database or signal a process.
- It uses the Python standard library only.
- It does not guess. If the kernel does not name the holder, the output says so.
