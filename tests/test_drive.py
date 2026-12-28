"""Google Drive as nheww uses it, against a stand-in for Google."""

from __future__ import annotations

import logging
import os
import stat

import httpx
import pytest

from nheww.drive import Approval, Drive, DriveFailed, Google
from tests.google import CLIENT_ID, CLIENT_SECRET, FakeGoogle, error

MB = 1024 * 1024


@pytest.fixture
def google() -> FakeGoogle:
    return FakeGoogle()


class Waits(list):
    async def __call__(self, seconds: float) -> None:
        self.append(seconds)


@pytest.fixture
def waits() -> Waits:
    return Waits()


@pytest.fixture
async def drive(google, waits, tmp_path):
    app = Google(CLIENT_ID, CLIENT_SECRET)
    Approval(tmp_path / "google-drive.json").save(google.refresh_token)
    async with Drive(app, Approval(tmp_path / "google-drive.json"), transport=google.transport, wait=waits) as drive:
        yield drive


@pytest.fixture
def file(tmp_path):
    path = tmp_path / "large"
    path.write_bytes(os.urandom(9 * MB + 17))
    return path


async def test_a_file_goes_and_comes_back_and_only_its_owner_can_read_the_approval(drive, google, file, tmp_path):
    folder = await drive.new_folder("nheww")
    await drive.upload(folder, file, "a.age")
    [kept] = await drive.files(folder)
    assert (kept.name, kept.gone) == ("a.age", None) and google.named("a.age")["content"] == file.read_bytes()
    await drive.download(kept, tmp_path / "back")
    assert (tmp_path / "back").read_bytes() == file.read_bytes()
    assert [one.name for one in await drive.folders()] == ["nheww"]

    await drive.mark(kept, "2026-12-02")
    assert (await drive.files(folder))[0].gone == "2026-12-02"
    await drive.mark(kept, None)
    assert (await drive.files(folder))[0].gone is None
    await drive.delete(kept.id)
    await drive.delete(kept.id)  # it is gone already
    assert await drive.files(folder) == []
    assert stat.S_IMODE((tmp_path / "google-drive.json").stat().st_mode) == 0o600


async def test_a_long_list_comes_in_pages(drive, google, tmp_path):
    google.page = 2
    folder = await drive.new_folder("nheww")
    (tmp_path / "small").write_bytes(b"x")
    for number in range(5):
        await drive.upload(folder, tmp_path / "small", str(number))
    assert [one.name for one in await drive.files(folder)] == list("01234")


async def test_an_upload_goes_on_from_where_the_line_dropped(drive, google, file, waits):
    folder = await drive.new_folder("nheww")
    google.drop_uploads = 3
    before = len(google.requests)
    await drive.upload(folder, file, "a.age")
    assert google.named("a.age")["content"] == file.read_bytes()
    assert len(google.sessions) == 1 and len(waits) == 3
    assert len(google.requests) - before < 12


async def test_an_upload_that_google_forgot_starts_again(drive, google, file):
    folder = await drive.new_folder("nheww")
    begin, forgotten = google._begin, []

    def forget_the_first(request, meta):
        answer = begin(request, meta)
        if not forgotten:
            forgotten.append(google.sessions.popitem())
        return answer

    google._begin = forget_the_first
    await drive.upload(folder, file, "a.age")
    assert google.names() == ["a.age"]


async def test_a_download_goes_on_from_where_the_line_dropped(drive, google, file, tmp_path):
    folder = await drive.new_folder("nheww")
    await drive.upload(folder, file, "a.age")
    [kept] = await drive.files(folder)

    class Half(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield file.read_bytes()[: 5 * MB]
            raise httpx.ReadError("the line dropped")

    google.troubles = [httpx.Response(200, stream=Half())]
    await drive.download(kept, tmp_path / "back")
    assert (tmp_path / "back").read_bytes() == file.read_bytes()


async def test_when_google_is_busy_it_waits_longer_each_time_and_gives_up_in_the_end(drive, google, waits):
    google.troubles = [error(403, "userRateLimitExceeded"), httpx.Response(429, headers={"retry-after": "30"}), httpx.Response(503), httpx.ConnectError("no network")]
    assert await drive.folders() == []
    assert len(waits) == 4 and waits[1] >= 30 and waits[3] > waits[0]

    google.troubles = [httpx.Response(503)] * 50
    with pytest.raises(DriveFailed) as failed:
        await drive.folders()
    assert failed.value.why == "busy" and len(google.troubles) > 30


@pytest.mark.parametrize(
    ("trouble", "why"),
    [("withdrawn", "withdrawn"), ("full", "full"), ("api off", "off"), ("other client", "client"), ("no network", "unreachable"), ("no approval", "withdrawn")],
)
async def test_each_trouble_has_its_name(drive, google, file, trouble, why, tmp_path):
    folder = await drive.new_folder("nheww")
    if trouble == "withdrawn":
        google.refresh_token = None  # and the pass nheww still has stops working
    elif trouble == "full":
        google.full = True
    elif trouble == "api off":
        google.troubles = [error(403, "accessNotConfigured")]
    elif trouble == "no network":
        google.troubles = [httpx.ConnectError("no network")] * 50
    else:
        drive = Drive(Google(CLIENT_ID, "changed"), drive.approval, transport=google.transport)
        if trouble == "no approval":
            (tmp_path / "google-drive.json").unlink()
    with pytest.raises(DriveFailed) as failed:
        await drive.upload(folder, file, "a.age")
    assert failed.value.why == why and google.names() == []


async def test_an_expired_pass_is_renewed(drive, google):
    await drive.folders()
    google.refresh_token = "refresh-9"
    drive.approval.save("refresh-9")
    assert await drive.folders() == []


async def test_the_approval_is_made_in_a_browser_that_is_somewhere_else(google, tmp_path, caplog, waits):
    caplog.set_level(logging.DEBUG)
    approval = Approval(tmp_path / "google-drive.json")
    async with Drive(Google(CLIENT_ID, CLIENT_SECRET), approval, transport=google.transport, wait=waits) as drive:
        google.refresh_token = None
        asked = drive.ask()
        arrived = google.approve(asked.address)
        for wrong in ("", "girassol", arrived.replace("state=", "state=x"), "http://127.0.0.1:1/?error=access_denied&state=" + asked.state):
            with pytest.raises(ValueError):
                await drive.approved(asked, wrong)
        assert not approval.exists()
        await drive.approved(asked, f"  {arrived}\n")
        assert approval.exists() and await drive.folders() == []
    assert "refresh-2" not in caplog.text and "access-for" not in caplog.text and CLIENT_SECRET not in caplog.text
    assert "refresh-2" not in repr(vars(drive)) and CLIENT_SECRET not in repr(vars(drive))
