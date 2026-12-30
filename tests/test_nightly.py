"""The copy of every night, here and on a stand-in for Google Drive, and what the conversa hears of it."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

import httpx
import pytest

from nheww.copies import RecoveryKey, records_name, taken
from nheww.drive import Approval, Drive, Google
from nheww.files import KeptFiles
from nheww.nightly import MSG_FAILED, MSG_WORKS_AGAIN, Backup, Nightly, alone, folder_of
from tests.google import CLIENT_ID, CLIENT_SECRET, FakeGoogle


@pytest.fixture
def google() -> FakeGoogle:
    return FakeGoogle()


@pytest.fixture
def key() -> RecoveryKey:
    return RecoveryKey.new()


class Nights:
    """A nheww whose nights the test makes pass."""

    def __init__(self, settings, store, conversa, google) -> None:
        settings.backup = True
        self.settings, self.store, self.conversa, self.google = settings, store, conversa, google
        self.files = KeptFiles(settings.files, store)
        self.waits: list[float] = []
        self.start()

    def start(self) -> None:
        self.backup = Backup(self.settings, self.store, self.drive)
        self.nightly = Nightly(self.backup, self.conversa)

    def drive(self) -> Drive:
        return Drive(Google(CLIENT_ID, CLIENT_SECRET), Approval(self.settings.google_approval), transport=self.google.transport, wait=self._wait)

    async def _wait(self, seconds: float) -> None:
        self.waits.append(seconds)

    def set_up(self, key: RecoveryKey) -> None:
        key.save(self.settings.backup_key)
        Approval(self.settings.google_approval).save(self.google.refresh_token)

    def at(self, text: str) -> datetime:
        return datetime.fromisoformat(text).replace(tzinfo=self.settings.tz)

    async def pass_to(self, text: str) -> str:
        """-> when it looks again."""
        again = await self.nightly.tick(self.at(text))
        return f"{again:%Y-%m-%d %H:%M}"

    async def receipt(self, letter: str) -> str:
        """A file somebody sent, by its name."""
        file = letter * 64 + ".jpg"
        self.files.folder.mkdir(exist_ok=True)
        (self.files.folder / file).write_bytes(f"receipt {letter}".encode())
        await self.store.keep_file(file, "image", 9, 1, 1)
        return file

    def here(self) -> list[str]:
        return sorted(p.name for p in self.settings.backups.glob("nheww-*.db"))

    def records(self, folder: str | None = None) -> list[str]:
        return [f"{at:%m-%d}" for name in self.google.names(folder) if (at := taken(name))]


@pytest.fixture
def nights(settings, store, conversa, google) -> Nights:
    return Nights(settings, store, conversa, google)


async def test_without_google_the_database_is_copied_next_to_it_once_a_day_at_three(nights, monkeypatch):
    assert await nights.pass_to("2026-12-02 02:00") == "2026-12-02 03:00" and nights.here() == []
    assert await nights.pass_to("2026-12-02 03:00") == "2026-12-03 03:00"
    assert nights.here() == ["nheww-2026-12-02_0300.db"]
    nights.start()  # after a restart too
    await nights.pass_to("2026-12-02 15:00")
    assert len(nights.here()) == 1

    async def full_disk(*_args, **_kwargs):
        raise OSError("No space left on device")

    monkeypatch.setattr("nheww.nightly.backup_now", full_disk)
    assert await nights.pass_to("2026-12-03 03:00") == "2026-12-03 04:00"
    assert await nights.pass_to("2026-12-03 04:00") == "2026-12-03 05:00"
    assert nights.conversa.texts == [MSG_FAILED["here"]]
    monkeypatch.undo()
    await nights.pass_to("2026-12-03 05:00")
    assert nights.here() == ["nheww-2026-12-02_0300.db", "nheww-2026-12-03_0500.db"]
    assert nights.conversa.texts == [MSG_FAILED["here"], MSG_WORKS_AGAIN] and nights.google.requests == []


async def test_after_a_night_with_pictures_and_documents_drive_has_only_copies_of_the_database(nights, google, key):
    nights.set_up(key)
    await nights.receipt("a")
    assert await nights.pass_to("2026-12-02 03:00") == "2026-12-03 03:00"
    await nights.receipt("b")
    await nights.pass_to("2026-12-03 03:00")
    assert google.folders() == [folder_of(key)]
    assert google.names() == ["nheww-2026-12-02_0300.db.gz.age", "nheww-2026-12-03_0300.db.gz.age"]
    for file in google.files.values():
        assert file["content"].startswith(b"age-encryption.org/v1") or not file["content"]
    # Next to the database only the newest closed copy stays.
    assert [p.name for p in nights.settings.backups.glob("*.age")] == ["nheww-2026-12-03_0300.db.gz.age"]
    assert nights.conversa.items == [] and len(await nights.files.names()) == 2


async def test_copies_that_are_too_old_are_deleted_first_in_the_folders_of_all_keys_and_nothing_else_is(nights, google, key):
    nights.set_up(key)
    await nights.pass_to("2026-12-01 03:00")
    new = RecoveryKey.new()
    new.save(nights.settings.backup_key)
    await nights.pass_to("2026-12-02 03:00")
    google.page = 2  # the list comes in pieces
    for made_for in (key, new):
        for day in ("2026-10-01", "2026-10-02", "2026-11-03"):
            google.sent_before(records_name(nights.at(f"{day} 03:00")), folder_of(made_for))
        google.by_hand(f"receipt-{made_for.name * 8}.pdf.age", folder_of(made_for))
        google.by_hand(f"férias {made_for.name}.jpg", folder_of(made_for))
    google.full = True  # with nothing deleted first there would never be room
    google.freed_by_deleting = True
    await nights.pass_to("2026-12-03 03:00")
    assert nights.records(folder_of(key)) == ["12-01"] and nights.records(folder_of(new)) == ["12-02", "12-03"]
    others = [name for name in google.names() if not taken(name)]
    assert len(others) == 4 and all(google.is_by_hand(name) for name in others)
    assert nights.conversa.texts == []


async def test_drive_keeps_thirty_days(nights, google, key):
    nights.set_up(key)
    start = nights.at("2026-12-01 03:00")
    for day in range(31):
        await nights.nightly.tick(start + timedelta(days=day))
    assert len(nights.records()) == 30 and nights.records()[0] == "12-02"


async def test_after_a_new_key_the_copies_of_the_old_one_stay_their_thirty_days(nights, google, key):
    nights.set_up(key)
    await nights.pass_to("2026-12-01 03:00")
    google.by_hand("férias.jpg", folder_of(key))
    new = RecoveryKey.new()
    new.save(nights.settings.backup_key)
    await nights.pass_to("2026-12-02 03:00")
    assert nights.records(folder_of(key)) == ["12-01"] and nights.records(folder_of(new)) == ["12-02"]
    await nights.pass_to("2026-12-31 03:00")
    # The folder stays: nheww cannot see whether somebody put something of their own in it.
    assert google.names(folder_of(key)) == ["férias.jpg"] and nights.records(folder_of(new)) == ["12-02", "12-31"]


async def test_a_failure_is_told_once_a_night_with_what_to_do_and_so_is_its_end(nights, google, key):
    nights.set_up(key)
    await nights.pass_to("2026-12-01 03:00")
    google.refresh_token, approval = None, google.refresh_token
    assert await nights.pass_to("2026-12-02 03:00") == "2026-12-02 04:00"
    nights.start()
    for hour in ("04", "05", "09"):
        await nights.pass_to(f"2026-12-02 {hour}:00")
    assert nights.conversa.texts == [MSG_FAILED["withdrawn"]] and "make backup-setup" in MSG_FAILED["withdrawn"]
    assert nights.here() == ["nheww-2026-12-01_0300.db", "nheww-2026-12-02_0300.db"]  # one here, however often it is tried
    await nights.pass_to("2026-12-03 03:00")
    assert nights.conversa.texts == [MSG_FAILED["withdrawn"]] * 2
    google.refresh_token = approval
    await nights.pass_to("2026-12-03 04:00")
    await nights.pass_to("2026-12-04 03:00")
    assert nights.conversa.texts == [MSG_FAILED["withdrawn"]] * 2 + [MSG_WORKS_AGAIN]
    assert nights.records() == ["12-01", "12-03", "12-04"]


@pytest.mark.parametrize("why", ["full", "unreachable"])
async def test_a_full_drive_and_a_lost_connection_are_told_too(nights, google, key, why):
    nights.set_up(key)
    google.full = why == "full"
    google.troubles = [httpx.ConnectError("no network")] * 20 if why == "unreachable" else []
    await nights.pass_to("2026-12-02 03:00")
    assert nights.conversa.texts == [MSG_FAILED[why]] and nights.records() == []


async def test_what_was_done_before_a_failure_is_not_done_again(nights, google, key):
    nights.set_up(key)
    await nights.pass_to("2026-12-01 03:00")
    for day in ("2026-10-01", "2026-10-02", "2026-10-03"):
        google.sent_before(records_name(nights.at(f"{day} 03:00")), folder_of(key))
    delete = google._delete

    def one_and_no_more(number: str) -> None:
        delete(number)
        google.troubles = [httpx.Response(500)] * 20

    google._delete = one_and_no_more
    await nights.pass_to("2026-12-02 03:00")
    assert len(google.names()) == 3 and nights.conversa.texts == [MSG_FAILED["busy"]]
    google._delete, google.troubles = delete, []
    google.requests.clear()
    await nights.pass_to("2026-12-02 04:00")
    assert nights.records() == ["12-01", "12-02"] and len(google.names()) == 2
    assert sum(method == "DELETE" for method, _ in google.requests) == 2


async def test_nights_nheww_was_off_are_told_once(nights, google, key):
    nights.set_up(key)
    # The first start ever, late in the day: there is nothing to miss.
    await nights.pass_to("2026-12-01 15:00")
    # Off at three and back soon after: the copy is of that night all the same.
    await nights.pass_to("2026-12-02 05:00")
    assert nights.conversa.texts == []
    await nights.pass_to("2026-12-03 10:00")
    assert nights.conversa.texts == ["⚠️ Fiquei sem fazer backup na madrugada de 03/12, porque estava desligado. Vou fazer um agora."]
    await nights.pass_to("2026-12-07 04:00")
    assert nights.conversa.texts[1:] == ["⚠️ Fiquei 3 noites sem fazer backup, de 04/12 a 06/12, porque estava desligado. Vou fazer um agora."]
    await nights.pass_to("2026-12-08 03:00")
    assert len(nights.conversa.texts) == 2 and nights.records() == ["12-01", "12-02", "12-03", "12-07", "12-08"]


async def test_two_copies_are_not_made_at_once(nights, key):
    with alone(nights.settings):
        assert await nights.pass_to("2026-12-02 03:00") == "2026-12-02 03:05"
    assert nights.conversa.texts == [] and nights.here() == []


async def test_the_approval_is_in_no_copy_and_no_log(nights, google, key, caplog):
    caplog.set_level(logging.DEBUG)
    nights.set_up(key)
    await nights.pass_to("2026-12-02 03:00")
    google.refresh_token = "another"
    await nights.pass_to("2026-12-03 03:00")
    for secret in ("refresh-1-secret", CLIENT_SECRET, key.public):
        assert secret not in caplog.text
        for path in nights.settings.backups.iterdir():
            assert secret.encode() not in path.read_bytes()


async def test_the_health_check_learns_that_it_stopped_but_a_long_upload_is_no_stop(nights):
    clock = [0.0]
    asleep = []

    async def sleep(seconds: float) -> None:
        asleep.append(await nightly.stopped())
        clock[0] += seconds + 120
        asleep.append(await nightly.stopped())
        raise RuntimeError("ended")

    nightly = Nightly(nights.backup, nights.conversa, monotonic=lambda: clock[0], sleep=sleep)
    nights.backup.moved = lambda: setattr(nights.backup, "moved_at", clock[0])
    with pytest.raises(RuntimeError):
        await nightly.run()
    assert asleep == [False, True] and await nightly.stopped()
