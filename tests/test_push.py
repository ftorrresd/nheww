"""Web Push below the HTTP interface: the encryption, against the example of its standard, and which
addresses the server may be sent to. Nothing here leaves this computer."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from nheww import push
from tests.phones import Browser, claims_of

ADDRESS = "https://push.example.net/push/abc"


def test_the_encryption_is_that_of_the_standard():
    """RFC 8291, section 5."""
    body = push.encrypt(
        b"When I grow up, I want to be a watermelon",
        "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4",
        "BTBZMqHH6r4Tts7J_aSIgg",
        padded=0,
        salt=push.unb64("DGv6ra1nlYgDCS1FRnbzlw"),
        own="yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw",
    )
    assert push.b64(body) == (
        "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A_yl95bQpu6cVPT"
        "pK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN"
    )


def test_every_text_is_as_long_as_the_others_and_fits():
    browser = Browser()
    short, long = (push.encrypt(text, browser.p256dh, browser.auth) for text in (b"oi", b"x" * 1500))
    assert len(short) == len(long) < 2744
    assert browser.read(short) == b"oi" and browser.read(long) == b"x" * 1500


def test_the_server_says_who_it_is_with_a_token_that_is_used_again_for_hours():
    now = datetime(2026, 12, 1, 15, tzinfo=UTC)
    key = push.ServerKey(push.new_key(), "https://example.duckdns.org")
    first = key.authorization(ADDRESS, now)
    assert claims_of(first) == {"aud": "https://push.example.net", "exp": int(now.timestamp()) + 12 * 3600, "sub": "https://example.duckdns.org"}
    assert key.authorization(ADDRESS, now + timedelta(hours=5)) == first
    assert claims_of(key.authorization(ADDRESS, now + timedelta(hours=7)))["exp"] == int(now.timestamp()) + 19 * 3600
    assert claims_of(key.authorization("https://other.example.net/x", now))["aud"] == "https://other.example.net"


@pytest.mark.parametrize("address", [
    "http://push.example.net/a", "https://push.example.net:8443/a", "https://10.0.0.5/a", "https://127.1/a", "https://2130706433/a", "https://0x7f.1/a",
    "https://[::1]/a", "https://localhost/a", "https://user@push.example.net/a", "https://push.example.net\\@10.0.0.5/a", "https://push.example.net/a b",
    "https://push.example.net/a\r\nx: y", "https://push.example.net:x/a", "file:///etc/passwd", "", "https://push.example.net/" + "a" * 1000,
])  # fmt: skip
def test_an_address_that_is_no_push_service_is_refused(address):
    with pytest.raises(push.Unusable):
        push.check(address)


@pytest.mark.parametrize("found", [
    ["127.0.0.1"], ["10.0.0.5"], ["172.18.0.2"], ["192.168.0.1"], ["169.254.169.254"], ["100.64.0.1"], ["0.0.0.0"], ["224.0.0.1"], ["::1"], ["fe80::1%eth0"],
    ["fd00::1"], ["::ffff:10.0.0.5"], ["64:ff9b::a00:5"], ["2002:a00:5::"], ["1.1.1.1", "10.0.0.5"], [],
])  # fmt: skip
async def test_a_name_that_leads_into_the_servers_own_network_is_not_connected_to(found, monkeypatch):
    async def look_up(host: str) -> list[str]:
        assert host == "push.example.net"
        return found

    connected = []

    async def connect(*args, **kwargs):
        connected.append(args)
        raise OSError

    monkeypatch.setattr(asyncio.get_running_loop(), "create_connection", connect)
    monkeypatch.setattr("anyio.connect_tcp", connect)
    services = push.PushServices(look_up)
    with pytest.raises(push.Unreachable):
        await services.post(ADDRESS, {"TTL": "1"}, b"x")
    assert connected == []
    await services.close()


async def test_the_connection_goes_to_the_address_that_was_looked_at(monkeypatch):
    """Otherwise a second look-up could give another one."""
    async def look_up(host: str) -> list[str]:
        return ["1.1.1.1"]

    connected = []

    async def connect(remote_host, *args, **kwargs):
        connected.append(remote_host)
        raise OSError

    monkeypatch.setattr("anyio.connect_tcp", connect)
    services = push.PushServices(look_up)
    with pytest.raises(push.Unreachable):
        await services.post(ADDRESS, {"TTL": "1"}, b"x")
    assert connected == ["1.1.1.1"]
    await services.close()


async def test_a_push_service_that_hangs_is_given_up(monkeypatch):
    async def look_up(host: str) -> list[str]:
        await asyncio.Event().wait()

    monkeypatch.setattr(push, "SECONDS", 0.01)
    services = push.PushServices(look_up)
    with pytest.raises(TimeoutError):
        await services.post(ADDRESS, {"TTL": "1"}, b"x")
    await services.close()
