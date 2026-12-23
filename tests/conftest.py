import json
import subprocess
import sys
from pathlib import Path

import pytest

BUSY = "database is locked"


class Connection:
    """A SQLite connection in its own process, so its locks are real and separate."""

    def __init__(self, database):
        command = [sys.executable, str(Path(__file__).with_name("holder.py")), str(database)]
        self.process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.pid = self.process.pid

    def sql(self, statement):
        self.process.stdin.write(statement + "\n")
        self.process.stdin.flush()
        return json.loads(self.process.stdout.readline())

    def close(self):
        self.process.stdin.close()
        self.process.wait(timeout=10)
        self.process.stdout.close()


@pytest.fixture
def connect():
    opened = []

    def open_connection(database):
        opened.append(Connection(database))
        return opened[-1]

    yield open_connection
    for connection in opened:
        if not connection.process.stdin.closed:
            connection.close()


@pytest.fixture(params=["rollback", "wal"])
def journal(request):
    return request.param


def create(connection, journal):
    connection.sql("pragma journal_mode=" + ("wal" if journal == "wal" else "delete"))
    connection.sql("create table t(x)")
    connection.sql("insert into t values (1)")


def lockwho(*arguments):
    command = [sys.executable, "-m", "lockwho", *map(str, arguments)]
    return subprocess.run(command, capture_output=True, text=True, timeout=30)


def holders(database):
    """What lockwho says, as {process ID: [lock names]}."""
    result = lockwho("--json", database)
    assert result.returncode in (0, 1), result.stderr
    report = json.loads(result.stdout)
    assert report["locked"] == bool(report["holders"]) == bool(result.returncode)
    return {holder["pid"]: holder["locks"] for holder in report["holders"]}
