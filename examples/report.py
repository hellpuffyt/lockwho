"""A report that keeps its read transaction open while it does something else.

python examples/report.py shop.db [seconds]
"""

import sqlite3
import sys
import time

connection = sqlite3.connect(sys.argv[1], isolation_level=None)
connection.execute("BEGIN")
print(
    "report: reading", connection.execute("SELECT count(*) FROM orders").fetchone()[0], "orders", flush=True
)
time.sleep(float(sys.argv[2]) if len(sys.argv) > 2 else 60)
