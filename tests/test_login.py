"""Logins, passwords and devices, over HTTP: what a phone does, and what it gets back."""

from __future__ import annotations

import asyncio
import logging
import re

import pytest

from tests.phones import ANDROID, IPHONE, PASSWORD, Casa, log_in


@pytest.fixture
async def casa(tmp_path):
    casa = Casa(tmp_path / "nheww.db")
    await casa.start()
    await casa.identity.set_login("Ana", PASSWORD)
    yield casa
    await casa.stop()


BROTLI_OF_WHOLE = bytes([11, 2, 128, 119, 104, 111, 108, 101, 3])  # "whole", as Node compresses it
HER = {"id": 1, "name": "Ana", "timezone": "America/Sao_Paulo"}


async def test_a_person_logs_in_once_and_stays_logged_in_after_a_restart(casa):
    phone = casa.phone()
    assert (await phone.get("/api/me")).status_code == 401

    answer = await log_in(phone, "  ana ")  # however it is capitalised or spaced
    assert (answer.status_code, answer.json()) == (200, HER)
    assert (await phone.get("/api/me")).json() == HER

    await casa.restart()
    assert (await phone.get("/api/me")).json() == HER


# --- devices --------------------------------------------------------------------------------------


async def test_a_person_sees_their_devices_and_disconnects_one(casa):
    phone = await casa.logged_in(agent=ANDROID)
    casa.pass_time(hours=2)
    tablet = await casa.logged_in(agent=IPHONE)

    listed = (await tablet.get("/api/devices")).json()["devices"]
    assert [(d["name"], d["this"], d["last_used_at"]) for d in listed] == [
        ("Safari no iPhone", True, "2026-12-01T17:00:00Z"), ("Chrome no Android", False, "2026-12-01T15:00:00Z"),
    ]
    assert (await tablet.delete(f"/api/devices/{listed[1]['id']}")).status_code == 204

    assert (await phone.get("/api/me")).status_code == 401  # at its next request
    assert (await tablet.get("/api/me")).status_code == 200
    assert (await tablet.delete(f"/api/devices/{listed[1]['id']}")).status_code == 404


async def test_disconnecting_the_device_in_use_logs_it_out(casa):
    phone = await casa.logged_in()
    [device] = (await phone.get("/api/devices")).json()["devices"]
    assert (await phone.delete(f"/api/devices/{device['id']}")).status_code == 204
    assert not phone.cookies and (await phone.get("/api/me")).status_code == 401


async def test_nobody_sees_or_disconnects_the_devices_of_someone_else(casa):
    await casa.identity.set_login("Bruno", "bicicleta azul")
    ana, bruno = await casa.logged_in(), await casa.logged_in("Bruno", "bicicleta azul")
    [hers] = (await ana.get("/api/devices")).json()["devices"]
    [his] = (await bruno.get("/api/devices")).json()["devices"]
    assert hers["id"] != his["id"]
    assert (await bruno.delete(f"/api/devices/{hers['id']}")).status_code == 404
    assert (await ana.get("/api/me")).status_code == 200


async def test_a_browser_that_logs_in_again_is_still_one_device(casa):
    phone = await casa.logged_in()
    await log_in(phone)
    assert len((await phone.get("/api/devices")).json()["devices"]) == 1


async def test_a_device_unused_for_90_days_is_logged_out_and_one_in_use_never_is(casa):
    unused, used = await casa.logged_in(), await casa.logged_in()
    for _ in range(3):
        casa.pass_time(days=29)
        answer = await used.get("/api/me")
        assert answer.status_code == 200
        # The browser is told to keep the token for another 90 days.
        assert "Max-Age=7776000;" in answer.headers["set-cookie"]
    casa.pass_time(days=3, seconds=-1)
    assert len((await used.get("/api/devices")).json()["devices"]) == 2
    casa.pass_time(seconds=1)
    assert len((await used.get("/api/devices")).json()["devices"]) == 1
    assert (await unused.get("/api/me")).status_code == 401
    assert (await used.get("/api/me")).status_code == 200


# --- passwords ------------------------------------------------------------------------------------


async def test_a_person_changes_their_own_password(casa):
    phone, other = await casa.logged_in(), await casa.logged_in()

    wrong = await phone.put("/api/password", json={"current": "não é esta", "new": "margarida branca"})
    assert (wrong.status_code, wrong.json()) == (400, {"error": "A senha atual está incorreta."})
    short = await phone.put("/api/password", json={"current": PASSWORD, "new": "margarida"})
    assert (short.status_code, short.json()) == (422, {"error": "A senha nova precisa ter pelo menos 10 caracteres."})
    assert (await phone.put("/api/password", json={"current": PASSWORD, "new": "margarida branca"})).status_code == 204

    assert (await log_in(casa.phone())).status_code == 401
    assert (await log_in(casa.phone(), password="margarida branca")).status_code == 200
    # Nobody has to log in again because of it.
    assert [(await p.get("/api/me")).status_code for p in (phone, other)] == [200, 200]


async def test_resetting_a_password_logs_out_all_of_that_persons_devices_and_no_others(casa):
    await casa.identity.set_login("Bruno", "bicicleta azul")
    hers = [await casa.logged_in(), await casa.logged_in()]
    his = await casa.logged_in("Bruno", "bicicleta azul")

    person, created, logged_out, _ = await casa.identity.set_login("Ana", "margarida branca")

    assert (person.name, created, logged_out) == ("Ana", False, 2)
    assert [(await p.get("/api/me")).status_code for p in [*hers, his]] == [401, 401, 200]
    assert (await log_in(casa.phone())).status_code == 401
    assert (await log_in(casa.phone(), password="margarida branca")).status_code == 200


async def test_a_password_is_the_same_however_its_accents_were_typed(casa):
    await casa.identity.set_login("Zoé", "ma\u00e7\u00e3 com canela")
    assert (await log_in(casa.phone(), "Zoe\u0301", "mac\u0327a\u0303 com canela")).status_code == 200


async def test_passwords_and_tokens_are_kept_only_as_hashes_and_are_not_logged(casa, caplog):
    caplog.set_level(logging.DEBUG)
    phone = await casa.logged_in()
    token = phone.cookies["__Host-nheww"]
    await log_in(casa.phone(), password="uma senha errada")
    await phone.put("/api/password", json={"current": PASSWORD, "new": "margarida branca"})
    await phone.put("/api/password", json={"current": 1, "new": ["margarida branca"]})
    await phone.get("/api/devices")

    kept = "\n".join(casa.db.conn.iterdump())
    assert "scrypt$" in kept and "Chrome no Android" in kept
    for secret in (token, PASSWORD, "uma senha errada", "margarida branca"):
        assert secret not in kept and secret not in caplog.text


# --- guessing -------------------------------------------------------------------------------------


async def test_wrong_passwords_are_slowed_down_then_refused_for_a_while(casa):
    phone = casa.phone()
    for _ in range(10):
        answer = await log_in(phone, password="um palpite")
        assert (answer.status_code, answer.json()) == (401, {"error": "Login ou senha incorretos."})
    assert casa.waits == [1, 2, 4, 8, 8, 8, 8]

    # Refused from anywhere, even with the right password, and insisting does not prolong it.
    casa.pass_time(minutes=14)
    refused = await log_in(casa.phone(address="198.51.100.4"))
    assert (refused.status_code, refused.json()) == (429, {"error": "Muitas tentativas. Tente de novo em 1 minuto."})
    assert refused.headers["retry-after"] == "60"
    casa.pass_time(minutes=1)
    assert (await log_in(phone)).status_code == 200


async def test_guesses_sent_at_the_same_moment_are_counted_one_by_one(casa):
    phone = casa.phone()
    answers = []
    for _ in range(5):  # five at a time: more than that find no room (test_flood.py)
        answers += await asyncio.gather(*(log_in(phone, password=f"palpite {n}") for n in range(5)))
    assert sorted(a.status_code for a in answers) == [401] * 10 + [429] * 15


async def test_a_login_typed_in_another_way_is_the_same_login_to_guess_at(casa):
    """"É" can be sent as one character or as two; that gives nobody ten more guesses."""
    await casa.identity.set_login("Érica", PASSWORD)
    ways = ["\u00c9rica", "E\u0301rica", " \u00e9RICA ", "e\u0301rica"]
    answers = [await log_in(casa.phone(), ways[n % 4], "um palpite") for n in range(11)]
    assert [a.status_code for a in answers] == [401] * 10 + [429]


async def test_a_device_already_logged_in_is_not_affected_by_guesses(casa):
    phone = await casa.logged_in()
    for _ in range(11):
        await log_in(casa.phone(address="198.51.100.4"), password="um palpite")
    assert (await phone.get("/api/me")).status_code == 200
    assert (await phone.put("/api/password", json={"current": PASSWORD, "new": "margarida branca"})).status_code == 204


async def test_an_address_is_limited_across_logins(casa):
    """30 for an address, over all the logins it tries; for IPv6 a whole /64 is one address."""
    for n in range(30):
        await log_in(casa.phone(address=f"2001:db8::{n + 1:x}"), f"pessoa {n}", "um palpite")
    assert (await log_in(casa.phone(address="2001:db8::ffff"))).status_code == 429
    assert (await log_in(casa.phone(address="2001:db8:0:1::1"))).status_code == 200


async def test_the_answer_never_tells_whether_a_login_exists(casa):
    async def guess(name: str) -> list[tuple]:
        casa.waits.clear()
        answers = [await log_in(casa.phone(address=f"address of {name}"), name, "um palpite") for _ in range(12)]
        return [*((a.status_code, a.text, sorted(a.headers)) for a in answers), tuple(casa.waits)]

    assert await guess("Ana") == await guess("Ninguém")


async def test_guessing_the_current_password_is_limited_too(casa):
    phone = await casa.logged_in()
    answers = [await phone.put("/api/password", json={"current": "um palpite", "new": "margarida branca"}) for _ in range(11)]
    assert [a.status_code for a in answers] == [400] * 10 + [429]


async def test_the_address_comes_from_the_proxy_and_from_nobody_else(tmp_path):
    casa = Casa(tmp_path / "nheww.db", proxies="172.20.0.0/24")
    await casa.start()
    try:
        await casa.identity.set_login("Ana", PASSWORD)

        async def refused_after_30(address: str, forwarded: str) -> int:
            for n in range(30):
                await log_in(casa.phone(address=address, **{"x-forwarded-for": forwarded.format(n)}), f"{address} {n}", "um palpite")
            return (await log_in(casa.phone(address=address, **{"x-forwarded-for": forwarded.format(99)}))).status_code

        # Through the proxy: what it adds at the end counts, not what the client wrote before.
        assert await refused_after_30("172.20.0.2", "10.0.0.{}, 198.51.100.4") == 429
        # The same proxy, for someone else.
        assert (await log_in(casa.phone(address="172.20.0.2", **{"x-forwarded-for": "198.51.100.5"}))).status_code == 200
        # Straight to the program, pretending to be a proxy.
        assert await refused_after_30("203.0.113.9", "10.0.1.{}") == 429
    finally:
        await casa.stop()


# --- other sites, and addresses without a device --------------------------------------------------


async def test_the_token_is_out_of_reach_of_scripts_other_sites_and_plain_http(casa):
    answer = await log_in(casa.phone())
    name, *attributes = answer.headers["set-cookie"].split("; ")
    assert name.startswith("__Host-nheww=") and len(name) > 50
    assert sorted(attributes) == ["HttpOnly", "Max-Age=7776000", "Path=/", "SameSite=Strict", "Secure"]
    assert name.removeprefix("__Host-nheww=") not in answer.text


@pytest.mark.parametrize("origin", ["https://outro.test", "http://nheww.test", "https://nheww.test:8443", "null", None])
async def test_a_request_from_another_site_changes_nothing(casa, origin):
    phone = await casa.logged_in()
    [device] = (await phone.get("/api/devices")).json()["devices"]
    del phone.headers["origin"]
    headers = {} if origin is None else {"origin": origin}

    changed = await phone.put("/api/password", json={"current": PASSWORD, "new": "margarida branca"}, headers=headers)
    removed = await phone.delete(f"/api/devices/{device['id']}", headers=headers)
    entered = await phone.post("/api/login", json={"login": "Ana", "password": PASSWORD}, headers=headers)

    assert [a.status_code for a in (changed, removed, entered)] == [403, 403, 403]
    assert (await phone.get("/api/me")).status_code == 200
    assert (await log_in(casa.phone())).status_code == 200


async def test_only_json_is_taken_and_not_much_of_it(casa):
    phone = casa.phone()
    form = await phone.post("/api/login", data={"login": "Ana", "password": PASSWORD})
    broken = await phone.post("/api/login", content="{", headers={"content-type": "application/json"})
    huge = await phone.post("/api/login", json={"login": "Ana", "password": "a" * 5_000})
    assert [a.status_code for a in (form, broken, huge)] == [415, 422, 413]
    assert form.json() == broken.json() == {"error": "Não deu certo. Feche o nheww, abra de novo e tente outra vez."}


async def test_the_files_of_the_app_go_compressed_to_whoever_can_open_them(tmp_path):
    static = tmp_path / "static"
    (static / "assets").mkdir(parents=True)
    (static / "index.html").write_text("<!doctype html>")
    (static / "assets" / "app-1a2b.js").write_text("whole")
    (static / "assets" / "app-1a2b.js.br").write_bytes(BROTLI_OF_WHOLE)
    casa = Casa(tmp_path / "nheww.db", static=static)
    await casa.start()
    try:
        for asked, compressed in (("gzip, deflate, br, zstd", True), ("br;q=0.5", True), ("gzip", False), ("br;q=0, gzip", False), ("", False)):
            async with casa.phone().stream("GET", "/assets/app-1a2b.js", headers={"accept-encoding": asked}) as answer:
                sent = b"".join([piece async for piece in answer.aiter_raw()])
            assert sent == (BROTLI_OF_WHOLE if compressed else b"whole"), asked
            assert answer.headers.get("content-encoding") == ("br" if compressed else None)
            assert answer.headers["content-type"].startswith("text/javascript")
            assert answer.headers["vary"] == "accept-encoding" and "immutable" in answer.headers["cache-control"]
        assert (await casa.phone().get("/assets/app-1a2b.js.br")).status_code == 401  # no address of its own
    finally:
        await casa.stop()


async def test_every_address_but_the_login_page_and_its_files_needs_a_device(tmp_path):
    static = tmp_path / "static"
    (static / "assets").mkdir(parents=True)
    (static / "index.html").write_text("<!doctype html>")
    (static / "assets" / "app-1a2b.js").write_text("1")
    casa = Casa(tmp_path / "nheww.db", static=static)
    await casa.start()
    try:
        addresses = [
            (method, re.sub(r"\{\w+:int\}", "1", route.path)) for route in casa.app.routes for method in sorted(route.methods)
        ]
        assert ("GET", "/api/me") in addresses and ("DELETE", "/api/devices/1") in addresses
        addresses += [("GET", "/api/nada"), ("GET", "/index.html"), ("GET", "/assets/"), ("GET", "/assets/../../nheww.db"), ("OPTIONS", "/api/me"), ("GET", "/api/login")]
        await casa.identity.set_login("Ana", PASSWORD)
        disconnected = await casa.logged_in()
        [device] = (await disconnected.get("/api/devices")).json()["devices"]
        token = disconnected.cookies["__Host-nheww"]
        await disconnected.delete(f"/api/devices/{device['id']}")

        for cookie in ({}, {"cookie": "__Host-nheww=inventado"}, {"cookie": f"__Host-nheww={token}"}):
            casa.pass_time(minutes=5)  # one address may only ask so much at once
            phone = casa.phone(**cookie)
            open_to_all = [(m, path) for m, path in addresses if (await phone.request(m, path)).status_code != 401]
            assert sorted(open_to_all) == [
                ("GET", "/"), ("GET", "/assets/app-1a2b.js"), ("HEAD", "/"), ("HEAD", "/assets/app-1a2b.js"),
                ("POST", "/api/login"), ("POST", "/compartilhar"),  # which keeps nothing: test_share.py
            ]
    finally:
        await casa.stop()
