# How the pictures were made

`tools/screenshots.py` starts the two programs in `examples/`, runs the commands below against the
locked database, and draws what they printed. Nothing is edited. Process IDs and times change with every run.

```sh
pip install . pillow==12.0.0
python tools/screenshots.py
```

It needs macOS, because it uses the system font Menlo, and a `sqlite3` command.
The pictures in this repository were made with Python 3.12 from `uv`. Homebrew's Python shows its long
installation path in the command line instead of `python`.

| Picture | Started first | Command in the picture |
|---|---|---|
| `writer-*.png`, `social-preview.png` | `python worker.py shop.db` | `sqlite3 shop.db "INSERT INTO orders VALUES ('milk')"`, then `lockwho shop.db` |
| `readers-*.png` | `python worker.py shop.db 0 delete`, then `python report.py shop.db` twice | the same |
| `watch-*.png` | `python worker.py shop.db 3 wal` | `lockwho --watch --for 4 shop.db` |
