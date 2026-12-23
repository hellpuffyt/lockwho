"""Real processes and real locks. SQLite's own "database is locked" error decides what is right."""

import hashlib
import json
import os
import signal
import subprocess
import sys
import time

import pytest
from conftest import BUSY, create, holders, lockwho


def test_idle_connections_are_not_reported(tmp_path, connect, journal):
    db = tmp_path / "app.db"
    first, second = connect(db), connect(db)
    create(first, journal)
    second.sql("select * from t")  # in WAL mode both now hold SHARED and the -shm "in use" lock
    assert holders(db) == {}
    text = lockwho(db).stdout
    assert "no transaction holds a lock right now" in text
    assert (f"pid {second.pid}" in text) == (journal == "wal")


def test_names_the_writer_that_blocks_a_second_writer(tmp_path, connect, journal):
    db = tmp_path / "app.db"
    writer, victim = connect(db), connect(db)
    create(writer, journal)
    writer.sql("begin immediate")

    assert victim.sql("begin immediate") == BUSY
    expected = ["WAL-WRITE", "WAL-READ"] if journal == "wal" else ["RESERVED", "SHARED"]
    assert holders(db) == {writer.pid: expected}

    writer.sql("commit")
    assert holders(db) == {}
    assert victim.sql("begin immediate") == []


def test_rollback_readers_that_block_a_commit(tmp_path, connect):
    db = tmp_path / "app.db"
    writer, reader, other = connect(db), connect(db), connect(db)
    create(writer, "rollback")
    for connection in (reader, other):
        connection.sql("begin")
        connection.sql("select * from t")
    writer.sql("begin")
    writer.sql("insert into t values (2)")

    assert writer.sql("commit") == BUSY
    assert holders(db) == {
        writer.pid: ["PENDING", "RESERVED", "SHARED"],
        reader.pid: ["SHARED"],
        other.pid: ["SHARED"],
    }
    # Naming only one reader would not be enough: the commit needs both to finish.
    reader.sql("commit")
    assert writer.sql("commit") == BUSY
    other.sql("commit")
    assert writer.sql("commit") == []
    assert holders(db) == {}


def test_wal_readers_that_block_a_checkpoint(tmp_path, connect):
    db = tmp_path / "app.db"
    writer, reader, other = connect(db), connect(db), connect(db)
    create(writer, "wal")
    for connection in (reader, other):
        connection.sql("begin")
        connection.sql("select * from t")
    assert writer.sql("insert into t values (2)") == []  # readers do not block a WAL writer

    assert holders(db) == {reader.pid: ["WAL-READ"], other.pid: ["WAL-READ"]}
    assert writer.sql("pragma wal_checkpoint(truncate)")[0][0] == 1  # 1 means it was blocked
    reader.sql("commit")
    other.sql("commit")
    assert writer.sql("pragma wal_checkpoint(truncate)")[0][0] == 0


def test_exclusive_transaction(tmp_path, connect):
    db = tmp_path / "app.db"
    writer, reader = connect(db), connect(db)
    create(writer, "rollback")
    writer.sql("begin exclusive")
    assert reader.sql("select * from t") == BUSY
    assert holders(db) == {writer.pid: ["EXCLUSIVE"]}


def test_exclusive_locking_mode_in_wal_has_no_shm_file(tmp_path, connect):
    db = tmp_path / "app.db"
    owner = connect(db)
    owner.sql("pragma locking_mode=exclusive")
    create(owner, "wal")
    assert not (tmp_path / "app.db-shm").exists()
    assert connect(db).sql("select * from t") == BUSY
    assert holders(db) == {owner.pid: ["EXCLUSIVE"]}


def test_new_database_is_still_empty_during_its_first_transaction(tmp_path, connect):
    db = tmp_path / "app.db"
    writer = connect(db)
    writer.sql("begin immediate")
    assert db.stat().st_size == 0
    assert holders(db) == {writer.pid: ["RESERVED", "SHARED"]}


def test_symbolic_link(tmp_path, connect):
    (tmp_path / "real").mkdir()
    db, link = tmp_path / "real" / "app.db", tmp_path / "link.db"
    writer = connect(db)
    create(writer, "wal")
    writer.sql("begin immediate")
    link.symlink_to(db)
    assert list(holders(link)) == [writer.pid]


def test_looking_changes_nothing_and_drops_no_lock(tmp_path, connect, journal):
    db = tmp_path / "app.db"
    writer, victim = connect(db), connect(db)
    create(writer, journal)
    writer.sql("begin immediate")
    writer.sql("insert into t values (2)")

    def state():
        files = sorted(tmp_path.iterdir())
        return [(f.name, f.stat().st_mtime_ns, hashlib.sha256(f.read_bytes()).digest()) for f in files]

    before = state()
    for _ in range(3):
        assert lockwho(db).returncode == 1
    assert state() == before
    assert victim.sql("begin immediate") == BUSY
    assert writer.sql("commit") == []
    assert victim.sql("pragma integrity_check") == [["ok"]]


def test_watch_times_a_lock(tmp_path, connect, journal):
    db = tmp_path / "app.db"
    writer = connect(db)
    create(writer, journal)
    command = [sys.executable, "-m", "lockwho", "--json", "--watch", "--interval", "0.02", str(db)]
    with subprocess.Popen(command, stdout=subprocess.PIPE, text=True) as watcher:
        started = time.monotonic()
        writer.sql("begin immediate")
        event = json.loads(watcher.stdout.readline())
        time.sleep(0.6)
        writer.sql("commit")
        held = time.monotonic() - started
        assert (event["event"], event["pid"]) == ("seen", writer.pid)
        assert "holder.py" in event["command"]
        while event["event"] != "gone" or event["lock"] not in ("RESERVED", "WAL-WRITE"):
            event = json.loads(watcher.stdout.readline())
        watcher.send_signal(signal.SIGINT)
        assert watcher.wait(timeout=10) == 1
    assert event["pid"] == writer.pid
    assert 0.4 <= event["held_at_least_s"] <= held  # never longer than the truth
    assert event["checks"] > 3


def test_watch_reports_a_lock_that_is_still_held(tmp_path, connect):
    db = tmp_path / "app.db"
    writer = connect(db)
    create(writer, "wal")
    writer.sql("begin immediate")
    result = lockwho("--for", "0.5", db)
    assert result.returncode == 1
    assert f"pid {writer.pid}  still held at the last look, held at least 0." in result.stdout


def test_watch_without_a_lock(tmp_path, connect):
    db = tmp_path / "app.db"
    create(connect(db), "rollback")
    result = lockwho("--for", "0.2", db)
    assert result.returncode == 0
    assert "No lock was seen" in result.stdout


def test_what_cannot_be_examined_is_exit_code_2(tmp_path):
    (tmp_path / "notes.txt").write_text("x" * 200)
    os.mkfifo(tmp_path / "pipe")  # opening a pipe without a writer would hang
    for name, reason in [
        ("missing.db", "No such file"),
        ("notes.txt", "not a SQLite database"),
        ("pipe", "not a regular file"),
        (".", "not a regular file"),
    ]:
        result = lockwho(tmp_path / name)
        assert (result.returncode, result.stdout) == (2, "")
        assert reason in result.stderr
    assert not (tmp_path / "missing.db").exists()


@pytest.mark.skipif(os.getuid() == 0, reason="root can read everything")
def test_unreadable_file_is_exit_code_2(tmp_path):
    (tmp_path / "app.db").touch(mode=0o000)
    assert lockwho(tmp_path / "app.db").returncode == 2


def test_file_name_cannot_control_the_terminal(tmp_path, connect):
    db = tmp_path / "a\x1b[31m.db"
    create(connect(db), "rollback")
    assert "\x1b" not in lockwho(db).stdout
    assert "\x1b" not in lockwho(tmp_path / "b\x1b[31m.db").stderr


OFD_HOLDER = """
import fcntl, struct, sys
file = open(sys.argv[1], "r+b")
macos = sys.platform == "darwin"
layout = "qqihh" if macos else "hhqqi4x"
start, length = int(sys.argv[2]), int(sys.argv[3])
kind = fcntl.F_WRLCK if length == 1 else fcntl.F_RDLCK
values = (start, length, 0, kind, 0) if macos else (kind, 0, start, length, 0)
fcntl.fcntl(file, 90 if macos else 37, struct.pack(layout, *values))  # F_OFD_SETLK
print("ready", flush=True)
sys.stdin.read()
"""


def test_lock_without_a_process_id(tmp_path, connect):
    """Open-file-description locks: Linux shows the holder in fdinfo, macOS does not say."""
    db = tmp_path / "app.db"
    create(connect(db), "wal")
    command = [sys.executable, "-c", OFD_HOLDER, f"{db}-shm", "120", "1"]
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as holder:
        assert holder.stdout.readline() == "ready\n"
        expected = None if sys.platform == "darwin" else holder.pid
        assert holders(db) == {expected: ["WAL-WRITE"]}
        if expected is None:
            assert "the kernel does not say which process" in lockwho(db).stdout
        holder.stdin.close()


def test_failed_read_then_write_is_shown_as_a_reader(tmp_path, connect):
    """SQLITE_BUSY_SNAPSHOT: nobody holds a lock against the failing process, and it is the one listed."""
    db = tmp_path / "app.db"
    first, second = connect(db), connect(db)
    create(first, "wal")
    first.sql("begin")
    first.sql("select * from t")
    second.sql("insert into t values (2)")
    assert first.sql("insert into t values (3)") == BUSY
    assert holders(db) == {first.pid: ["WAL-READ"]}


def test_unnamed_reader_next_to_a_named_one(tmp_path, connect):
    db = tmp_path / "app.db"
    writer, reader = connect(db), connect(db)
    create(writer, "rollback")
    command = [sys.executable, "-c", OFD_HOLDER, str(db), str(0x40000002), "510"]
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as holder:
        assert holder.stdout.readline() == "ready\n"
        reader.sql("begin")
        reader.sql("select * from t")
        unnamed = None if sys.platform == "darwin" else holder.pid
        assert holders(db) == {reader.pid: ["SHARED"], unnamed: ["SHARED"]}
        assert ("at least 2 processes" in lockwho(db).stdout) == (unnamed is None)
        holder.stdin.close()


def test_idle_wal_connection_blocks_a_change_of_journal_mode(tmp_path, connect):
    db = tmp_path / "app.db"
    first, idle = connect(db), connect(db)
    create(first, "wal")
    idle.sql("select * from t")
    assert first.sql("pragma journal_mode=delete") == BUSY
    report = json.loads(lockwho("--json", db).stdout)
    assert not report["locked"]
    assert {process["pid"] for process in report["idle"]} == {first.pid, idle.pid}
    idle.close()
    assert first.sql("pragma journal_mode=delete") == [["delete"]]


def test_checkpoint_that_waits_for_a_reader(tmp_path, connect):
    db = tmp_path / "app.db"
    checkpointer, reader, victim = connect(db), connect(db), connect(db)
    create(checkpointer, "wal")
    reader.sql("begin")
    reader.sql("select * from t")
    checkpointer.sql("insert into t values (2)")
    checkpointer.sql("pragma busy_timeout=5000")
    checkpointer.process.stdin.write("pragma wal_checkpoint(truncate)\n")
    checkpointer.process.stdin.flush()
    deadline = time.monotonic() + 4
    while checkpointer.pid not in holders(db) and time.monotonic() < deadline:
        pass
    assert victim.sql("begin immediate") == BUSY
    found = holders(db)
    assert {"WAL-WRITE", "WAL-CHECKPOINT"} <= set(found[checkpointer.pid])
    assert found[reader.pid] == ["WAL-READ"]
    text = lockwho(db).stdout
    assert "running a blocking checkpoint" in text
    assert "write transaction" not in text
    reader.sql("commit")
    assert json.loads(checkpointer.process.stdout.readline())[0][0] == 0


def test_last_wait_of_a_watch_is_cut_short(tmp_path, connect):
    db = tmp_path / "app.db"
    writer = connect(db)
    create(writer, "rollback")
    command = [sys.executable, "-m", "lockwho", "--json", "--for", "1.5", "--interval", "60", str(db)]
    started = time.monotonic()
    with subprocess.Popen(command, stdout=subprocess.PIPE, text=True) as watcher:
        time.sleep(0.8)  # after the first look
        writer.sql("begin immediate")
        assert watcher.wait(timeout=20) == 1  # the look at the end saw it
        assert '"seen"' in watcher.stdout.read()
    assert time.monotonic() - started < 10


def test_watch_reports_what_it_saw_when_the_file_disappears(tmp_path, connect):
    db = tmp_path / "app.db"
    writer = connect(db)
    create(writer, "rollback")
    writer.sql("begin immediate")
    command = [sys.executable, "-m", "lockwho", "--json", "--watch", str(db)]
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as watcher:
        watcher.stdout.readline()
        db.unlink()
        out, error = watcher.communicate(timeout=10)
    assert watcher.returncode == 2
    assert '"held"' in out and "No such file" in error


def test_a_crash_or_odd_argument_never_looks_like_a_lock(tmp_path, monkeypatch):
    db = tmp_path / "é.db"
    db.touch()
    assert lockwho("--for", "1", "--interval", "1e10", db).returncode == 2
    monkeypatch.setenv("PYTHONIOENCODING", "ascii")
    result = lockwho(db)
    assert (result.returncode, result.stderr) == (0, "")
    assert "\\xe9.db" in result.stdout
