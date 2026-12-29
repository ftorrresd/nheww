"""What strangers can take from nheww, and what the casa keeps: over HTTP, with a few of them. The
flood itself is `make flood`, against the production setup."""

from __future__ import annotations

import asyncio
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

from tests.phones import PASSWORD, Casa, ServedCasa, log_in


@pytest.fixture
async def casa(tmp_path):
    (static := tmp_path / "static").mkdir()
    (static / "index.html").write_text("<!doctype html>")
    casa = Casa(tmp_path / "nheww.db", static=static)
    await casa.start()
    await casa.identity.set_login("Ana", PASSWORD)
    yield casa
    await casa.stop()


async def test_guesses_from_many_addresses_find_the_line_full_and_are_not_counted(casa):
    casa.work = 2**14  # a check that takes a while, though not as long as the real one
    await casa.restart()
    await casa.identity.set_login("Ana", PASSWORD)
    ana = await casa.logged_in()
    guesses = [log_in(casa.phone(address=f"198.51.100.{n}"), password="um palpite") for n in range(40)]
    changing = ana.put("/api/password", json={"current": PASSWORD, "new": "margarida branca"})
    *answers, changed = await asyncio.gather(*guesses, changing)

    assert Counter(a.status_code for a in answers) == {401: 6, 503: 34}  # one at a time, five in line
    [refused] = {(a.text, a.headers["retry-after"]) for a in answers if a.status_code == 503}
    assert refused == ('{"error":"O nheww está muito ocupado agora. Tente de novo em alguns segundos."}', "5")
    assert changed.status_code == 204  # whoever is logged in only waits
    # Six wrong passwords, not forty: the right one is still taken, after a pause.
    assert (await log_in(casa.phone(), password="margarida branca")).status_code == 200


# --- requests without a login ---------------------------------------------------------------------


async def ask(casa, address: str, times: int, path: str = "/api/me", **headers) -> Counter:
    phone = casa.phone(address=address, **headers)
    return Counter([(await phone.get(path)).status_code for _ in range(times)])


async def test_an_address_has_so_many_requests_without_a_login_and_then_so_many_a_second(casa):
    ana = await casa.logged_in(address="198.51.100.7")  # behind the same address as the stranger
    assert await ask(casa, "198.51.100.7", 299) == {401: 299}  # and one to log in
    refused = await casa.phone(address="198.51.100.7").get("/")
    assert (refused.status_code, refused.headers["retry-after"]) == (429, "5")
    assert refused.json() == {"error": "O nheww está muito ocupado agora. Tente de novo em alguns segundos."}

    for path in ("/", "/api/me", "/api/conversa"):  # a device that is logged in is not counted
        assert (await ana.get(path)).status_code == 200
    assert await ask(casa, "198.51.100.8", 1) == {401: 1}
    casa.pass_time(seconds=2)
    assert await ask(casa, "198.51.100.7", 25) == {401: 20, 429: 5}
    casa.pass_time(minutes=1)
    assert await ask(casa, "198.51.100.7", 301) == {401: 300, 429: 1}


async def test_an_ipv6_network_is_one_address(casa):
    for n in range(3):
        await ask(casa, f"2001:db8::{n + 1}", 100)
    assert await ask(casa, "2001:db8::ffff", 1) == {429: 1}
    assert await ask(casa, "2001:db8:0:1::1", 1) == {401: 1}


async def test_an_invented_token_is_a_request_without_a_login(casa):
    assert await ask(casa, "198.51.100.7", 301, cookie="__Host-nheww=inventado") == {401: 300, 429: 1}


async def test_the_health_check_is_never_refused(casa):
    """It asks from inside the container. A flood must not make nheww look stopped."""
    assert await ask(casa, "127.0.0.1", 400) == {401: 400}


async def test_requests_without_a_login_share_a_fixed_room(casa):
    """Here they stay in it because a login waits after some wrong passwords."""
    ana = await casa.logged_in()
    addresses = [f"198.51.100.{n}" for n in range(4)]
    for n in range(40):
        await log_in(casa.phone(address=addresses[n % 4]), f"pessoa {n}", "um palpite")
    over = asyncio.Event()
    casa.identity._wait = lambda seconds: over.wait()

    more = [log_in(casa.phone(address=addresses[n % 4]), f"outra {n}", "um palpite") for n in range(80)]
    waiting = [asyncio.create_task(one) for one in more]
    refused, _ = await asyncio.wait(waiting, timeout=0.5)
    assert Counter(one.result().status_code for one in refused) == {503: 16}  # at once; 64 have a place
    assert await ask(casa, "203.0.113.9", 1) == {503: 1}
    assert (await ana.get("/api/me")).status_code == 200
    assert (await ana.get("/")).status_code == 200

    over.set()
    await asyncio.gather(*waiting)
    assert await ask(casa, "203.0.113.9", 1) == {401: 1}


# --- what they leave behind -----------------------------------------------------------------------


async def test_someone_who_leaves_in_the_middle_of_a_request_leaves_nothing_in_the_log(tmp_path, caplog):
    casa = ServedCasa(tmp_path / "nheww.db")
    await casa.start()
    try:
        host, port = "127.0.0.1", int(casa.site.rpartition(":")[2])
        head = f"POST /api/login HTTP/1.1\r\nHost: localhost:{port}\r\nOrigin: {casa.site}\r\nContent-Type: application/json\r\nContent-Length: 100\r\n\r\n"
        for sent in (head, head + "{", "GET / HTTP/1.1\r\nHost: x\r\n", "nonsense\r\n\r\n"):
            _, writer = await asyncio.open_connection(host, port)
            writer.write(sent.encode())
            await writer.drain()
            await asyncio.sleep(0.05)  # it is waiting for the rest
            writer.close()
            await writer.wait_closed()
        assert (await casa.phone().get("/api/me")).status_code == 401
    finally:
        await casa.stop()
    assert caplog.records == []


@pytest.mark.parametrize("address", ["93.184.215.14", "2606:4700::1111", "192.0.2.10", "100.64.0.1", "169.254.169.254", "0.0.0.0", "::ffff:93.184.215.14", "example.duckdns.org", "localhost", ""])
def test_the_flood_refuses_whatever_is_not_a_private_address(address):
    folder = Path(__file__).parent.parent / "scripts" / "flood"
    if not folder.exists():
        pytest.skip("needs the repository")
    for script, more in (("strangers.py", [address, "10.213.0.2", "--sources=10.213.1.1"]), ("strangers.py", ["10.213.0.2", address, "--sources=10.213.1.1"]), ("casa.py", [address, "senha", "--seconds=1"])):
        done = subprocess.run([sys.executable, str(folder / script), *more], capture_output=True, text=True, timeout=10)
        assert done.returncode == 1 and done.stderr.startswith("Refused: "), done.stderr
