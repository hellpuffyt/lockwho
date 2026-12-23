"""A worker with a common mistake: it does slow work inside a write transaction.

python examples/worker.py shop.db [seconds] [journal mode]
"""

import sqlite3
import sys
import time

seconds = float(sys.argv[2]) if len(sys.argv) > 2 else 60
journal = sys.argv[3] if len(sys.argv) > 3 else "wal"
connection = sqlite3.connect(sys.argv[1], isolation_level=None)
connection.execute(f"PRAGMA journal_mode={journal}")
connection.execute("CREATE TABLE IF NOT EXISTS orders(item TEXT)")

connection.execute("BEGIN IMMEDIATE")
connection.execute("INSERT INTO orders VALUES ('tea')")
print("worker: write transaction open", flush=True)
time.sleep(seconds)  # stands for a slow network call
connection.execute("COMMIT")
