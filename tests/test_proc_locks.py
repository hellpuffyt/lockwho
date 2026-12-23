"""The Linux table is text, so its parser can be tested everywhere."""

import sys

import pytest

from lockwho.kernel import Lock, parse_proc_lock

DEVICE = "fe:01:2049"


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("1: POSIX  ADVISORY  WRITE 812 fe:01:2049 120 120", Lock(812, True, 120, 120)),
        (
            "2: POSIX  ADVISORY  READ 9 fe:01:2049 1073741826 1073742335",
            Lock(9, False, 0x40000002, 0x400001FF),
        ),
        ("3: POSIX  ADVISORY  WRITE 9 fe:01:2049 0 EOF", Lock(9, True, 0, sys.maxsize)),
        ("1: -> POSIX  ADVISORY  WRITE 813 fe:01:2049 120 120", None),  # waiting, not holding
        ("4: POSIX  ADVISORY  WRITE 9 fe:01:20490 0 EOF", None),  # another file
        ("5: FLOCK  ADVISORY  WRITE 9 fe:01:2049 0 EOF", None),  # SQLite does not use flock here
        ("6: OFDLCK ADVISORY  WRITE -1 fe:01:2049 120 120", Lock(None, True, 120, 120, True)),
    ],
)
def test_parse(line, expected):
    assert parse_proc_lock(line, DEVICE) == expected


def test_fdinfo_line_keeps_an_ownerless_lock():
    assert parse_proc_lock("1: OFDLCK ADVISORY  WRITE -1 fe:01:2049 120 120") == Lock(
        None, True, 120, 120, True
    )
