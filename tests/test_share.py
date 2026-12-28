"""What another app shared, when it reaches the program and not the service worker of the app."""

from __future__ import annotations

import pytest

from tests.phones import PASSWORD, Casa


@pytest.fixture
async def program(tmp_path):
    casa = Casa(tmp_path / "nheww.db")
    await casa.start()
    await casa.identity.set_login("Ana", PASSWORD)
    yield casa
    await casa.stop()


@pytest.mark.parametrize("who", ["Ana", "nobody", "another site"])
async def test_a_share_that_reaches_the_program_is_dropped_and_leads_to_the_app(program, who):
    phone = await program.logged_in() if who == "Ana" else program.phone()
    phone.headers["origin"] = "https://outro.example" if who == "another site" else "null"
    answer = await phone.post("/compartilhar", files={"arquivos": ("pix.pdf", b"%PDF-" + b"x" * 200_000)}, data={"text": "segredo"})
    assert (answer.status_code, answer.headers["location"]) == (303, "/#/compartilhado")
    assert await program.store.conversa() == []
    assert not program.files.folder.exists() or list(program.files.folder.iterdir()) == []


async def test_only_that_address_takes_what_did_not_come_from_the_app(program):
    phone = await program.logged_in()
    phone.headers["origin"] = "null"
    for address in ("/api/conversa", "/api/files", "/", "/compartilhar/"):
        assert (await phone.post(address, content=b"x")).status_code == 403, address
    assert (await phone.put("/compartilhar")).status_code == 403


async def test_a_stranger_cannot_keep_the_program_reading(program):
    read = 0

    async def endless():
        nonlocal read
        while True:
            read += 1
            yield b"x" * 65536

    answer = await program.phone(origin="null").post("/compartilhar", content=endless())
    assert answer.status_code == 413 and read < 10
