"""What a copy is: made with a key that can only close, opened with the recovery key."""

from __future__ import annotations

import gzip
import sqlite3
from datetime import datetime
from hashlib import sha256

import pyrage
import pytest

from nheww import copies
from nheww.copies import CannotOpen, NotAKey, RecoveryKey, Sealer


@pytest.fixture
def key() -> RecoveryKey:
    return RecoveryKey.new()


@pytest.fixture
def records(tmp_path):
    path = tmp_path / "nheww.db"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE casa (name TEXT)")
    conn.executemany("INSERT INTO casa VALUES (?)", [(f"Sabor Mineiro {n}",) for n in range(20_000)])
    conn.commit()
    conn.close()
    return path


def test_what_the_server_closes_only_the_recovery_key_opens(key, records, tmp_path):
    closed, opened = tmp_path / "closed", tmp_path / "opened"
    Sealer(key.public).seal_records(records, closed)
    assert b"Sabor Mineiro" not in closed.read_bytes() and closed.stat().st_size < records.stat().st_size
    key.open_records(closed, opened)
    assert opened.read_bytes() == records.read_bytes()

    with pytest.raises(CannotOpen) as wrong:
        RecoveryKey.new().open_records(closed, tmp_path / "other")
    assert wrong.value.other_key and not (tmp_path / "other").exists()


def test_a_copy_opens_without_nheww(key, records, tmp_path):
    """With any program that knows age, and gunzip."""
    closed = tmp_path / "closed"
    Sealer(key.public).seal_records(records, closed)
    plain = pyrage.decrypt(closed.read_bytes(), [pyrage.x25519.Identity.from_str(key.text)])
    assert gzip.decompress(plain) == records.read_bytes()


@pytest.mark.parametrize("harm", ["cut", "changed", "empty", "something else"])
def test_a_damaged_copy_is_noticed_and_leaves_nothing_behind(key, records, tmp_path, harm):
    closed, opened = tmp_path / "closed", tmp_path / "opened"
    Sealer(key.public).seal_records(records, closed)
    good = closed.read_bytes()
    middle = len(good) // 2
    closed.write_bytes({
        "cut": good[:middle], "changed": good[:middle] + bytes([good[middle] ^ 1]) + good[middle + 1:],
        "empty": b"", "something else": b"%PDF-1.7 nothing of ours",
    }[harm])
    with pytest.raises(CannotOpen) as damaged:
        key.open_records(closed, opened)
    assert not damaged.value.other_key and not opened.exists()


def test_a_receipt_has_the_same_name_every_night_and_the_name_says_nothing(key, tmp_path):
    receipt = tmp_path / "receipt"
    receipt.write_bytes(b"\xff\xd8\xff a receipt")
    file = sha256(receipt.read_bytes()).hexdigest() + ".jpg"
    sealer = Sealer(key.public)
    name = sealer.receipt_name(file)
    assert name == key.receipt_name(file) and copies.is_receipt(name) and name.endswith(".jpg.age")
    # Whoever has the same file cannot tell that this is it.
    assert file[:64] not in name and Sealer(RecoveryKey.new().public).receipt_name(file) != name

    closed, opened = tmp_path / name, tmp_path / "opened"
    sealer.seal_receipt(receipt, closed)
    key.open_receipt(closed, opened, file)
    assert opened.read_bytes() == receipt.read_bytes()
    with pytest.raises(CannotOpen):  # another receipt, under the name of this one
        key.open_receipt(closed, tmp_path / "other", "0" * 64 + ".jpg")
    assert not (tmp_path / "other").exists()


def test_the_name_of_a_copy_says_when_it_was_made():
    moment = datetime(2026, 12, 2, 3, 0)
    name = copies.records_name(moment)
    assert name == "nheww-2026-12-02_0300.db.gz.age" and copies.taken(name) == moment
    assert copies.taken("nheww-2026-12-02_0300 (1).db.gz.age") == moment  # saved twice by a browser
    for other in ("nheww-2026-12-02_0300.db", "nheww-2026-99-02_0300.db.gz.age", "notes.age", "receipt-" + "0" * 64 + ".jpg.age"):
        assert copies.taken(other) is None


def test_the_recovery_key_can_be_typed_from_paper(key):
    groups = key.groups
    assert len(groups) == 15 and {len(group) for group in groups[:-1]} == {4}
    for typed in (key.text, key.text.lower(), "AGE-SECRET-KEY-1 " + " ".join(groups), " ".join(groups).lower() + "\n", "-".join(groups)):
        assert RecoveryKey.read(typed).public == key.public
    changed = "Q" if groups[3][0] != "Q" else "P"
    for wrong in ("", "girassol", key.text[:-1], " ".join([*groups[:3], changed + groups[3][1:], *groups[4:]]), key.public):
        with pytest.raises(NotAKey):
            RecoveryKey.read(wrong)
    assert key.groups[5] not in repr(key)  # it is in no log by accident
