"""A separate process with one SQLite connection. Reads one SQL statement per line, answers with JSON."""

import json
import sqlite3
import sys

connection = sqlite3.connect(sys.argv[1], isolation_level=None, timeout=0)
for statement in sys.stdin:
    try:
        print(json.dumps(connection.execute(statement).fetchall()), flush=True)
    except sqlite3.Error as error:
        print(json.dumps(str(error)), flush=True)
