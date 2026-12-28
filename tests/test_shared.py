"""Sharing to nheww from another app: what the program does with a share that no service worker took,
and the whole way in a real browser, like test_browser.py."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

import base64
import json
import os

import pytest
from playwright.async_api import Page, expect

from tests.pdfs import pdf
from tests.phones import PASSWORD, Casa
from tests.pictures import receipt
from tests.test_browser import (  # noqa: F401
    AXE,
    COMPUTER,
    PHONE,
    bruno,
    bubbles,
    casa,
    chromium,
    dev,
    enter,
    field,
    new_page,
    playwright,
    said,
    stored,
)
from tests.test_browser_files import choose, file, send, tray
from tests.test_installed import on_the_device, opened_again, until

SHARED = "/#/compartilhado"
SHOTS = os.environ.get("NHEWW_SHOTS")  # a folder, to look at what these tests see


# --- without a service worker, over HTTP -----------------------------------------------------------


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
    assert (answer.status_code, answer.headers["location"]) == (303, SHARED)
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


# --- in a browser ---------------------------------------------------------------------------------


async def share(page: Page, *files: dict, title: str = "", text: str = "") -> None:
    """As Chrome on Android does it: the form of the manifest, in the app's own window, from no page
    of the app. (Another site can do the same.)"""
    address = "/".join(page.url.split("/")[:3])
    await page.goto("about:blank")
    given = [{"name": f["name"], "type": f["mimeType"], "data": base64.b64encode(f["buffer"]).decode()} for f in files]
    await page.evaluate("""([address, title, text, files]) => {
        const form = document.createElement('form');
        Object.assign(form, { method: 'POST', enctype: 'multipart/form-data', action: address + '/compartilhar' });
        for (const [name, value] of Object.entries({ title, text })) {
            if (value) form.append(Object.assign(document.createElement('textarea'), { name, value }));
        }
        const field = Object.assign(document.createElement('input'), { type: 'file', name: 'files', multiple: true });
        const all = new DataTransfer();
        for (const { name, type, data } of files) {
            all.items.add(new File([Uint8Array.from(atob(data), c => c.charCodeAt(0))], name, { type }));
        }
        field.files = all.files;
        if (files.length) form.append(field);
        document.body.append(form);
        form.submit();
    }""", [address, title, text, given])
    await page.wait_for_url(f"{address}/**")


async def installed(page: Page) -> None:
    await until(page, "navigator.serviceWorker.controller?.state === 'activated'")


async def texts_sent(casa) -> list[str]:
    return [item["text"] for item in await casa.store.conversa()]


NOT_RECEIVED = "Não recebi o que você compartilhou. Compartilhe de novo. Pode ser foto, PDF ou texto."
OUTSIDE = "Veio de outro app. Confira antes de enviar."
PIX = pdf([["TOTAL 9,00"]])


async def test_what_was_shared_is_shown_with_a_place_for_a_note_and_goes_when_told(casa, bruno, new_page):
    page = await new_page()
    await enter(page)
    await installed(page)
    await share(page, file("a.jpg", receipt()), file("pix.pdf", PIX), title="Comprovante")
    await expect(tray(page)).to_have_count(2)
    await expect(page.get_by_role("button", name="Tirar pix.pdf")).to_be_visible()
    await expect(page.get_by_text(OUTSIDE)).to_be_visible()
    await expect(field(page)).to_have_value("")
    assert await texts_sent(casa) == []
    await field(page).fill("almoço")
    await send(page)
    await expect(page.locator("progress, .time [aria-label='Esperando para enviar']")).to_have_count(0)
    [item] = (await bruno.get("/api/conversa")).json()["items"]
    assert (item["text"], [f["kind"] for f in item["files"]]) == ("almoço", ["image", "pdf"])
    await expect(page.get_by_text(OUTSIDE)).to_have_count(0)
    await stored(page)
    await page.reload()  # nothing is there a second time
    await expect(bubbles(page)).to_have_text(["almoço"])
    await expect(tray(page)).to_have_count(0)


async def test_text_is_shared_too_and_a_title_only_when_there_is_nothing_else(casa, new_page):
    page = await new_page()
    await enter(page)
    await installed(page)
    await share(page, title="Pix", text="Pix de R$ 50,00\npara a Ronalda")
    await expect(field(page)).to_have_value("Pix de R$ 50,00\npara a Ronalda")
    await field(page).fill("")
    await stored(page)
    await share(page, title="Só o título")
    await expect(field(page)).to_have_value("Só o título")
    assert await texts_sent(casa) == []


async def test_sharing_loses_nothing_of_the_message_being_written_and_adds_to_what_was_shared(casa, bruno, new_page):
    await said(casa, 2, "quanto foi?")
    page = await new_page()
    await enter(page)
    await installed(page)
    await page.get_by_role("button", name="Responder a Bruno").focus()
    await page.keyboard.press("Enter")
    await field(page).fill("foi isto")
    await choose(page, file("a.jpg", receipt()))
    await expect(tray(page)).to_have_count(1)
    await stored(page)
    await share(page, file("um.pdf", PIX), text="Pix enviado")
    await expect(tray(page)).to_have_count(2)
    await expect(field(page)).to_have_value("foi isto\nPix enviado")
    await stored(page)
    await share(page, file("dois.pdf", pdf([["TOTAL 8,00"]])), file("um.pdf", PIX))  # the same one twice is one
    await expect(tray(page)).to_have_count(3)
    await expect(page.locator("#replying")).to_contain_text("quanto foi?")
    await send(page)
    await expect(page.locator("progress, .time [aria-label='Esperando para enviar']")).to_have_count(0)
    item = (await bruno.get("/api/conversa")).json()["items"][-1]
    assert (item["text"], item["quote"], len(item["files"])) == ("foi isto\nPix enviado", 1, 3)


async def test_a_picture_that_was_still_being_made_ready_is_not_lost_either(casa, new_page):
    page = await new_page()
    await enter(page)
    await installed(page)
    await page.evaluate("() => { HTMLImageElement.prototype.decode = () => new Promise(() => {}); }")  # a very slow phone
    await choose(page, file("a.jpg", receipt()))
    await expect(page.get_by_text("Preparando os arquivos…")).to_be_attached()
    await stored(page)
    await share(page, file("pix.pdf", PIX))
    await expect(tray(page)).to_have_count(2)


async def test_shared_files_follow_the_rules_of_attached_ones(casa, new_page):
    page = await new_page()
    await enter(page)
    await installed(page)
    await share(page, file("notas.docx", b"PK\x03\x04", "application/zip"), file("a.jpg", receipt()))
    await expect(page.get_by_role("alert")).to_have_text("Não consigo ler “notas.docx”. Envie uma imagem ou um PDF.")
    await expect(tray(page)).to_have_count(1)
    await stored(page)
    await share(page, *(file(f"{n}.jpg", receipt(width=300 + n)) for n in range(12)))
    await expect(page.get_by_role("alert")).to_have_text("Envie até 10 arquivos por mensagem.")
    await expect(tray(page)).to_have_count(10)


async def test_who_is_not_logged_in_logs_in_and_it_is_still_there(casa, new_page):
    page = await new_page()
    await installed(page)
    await share(page, file("um.pdf", PIX))
    await expect(page.get_by_text("Entre para enviar o que você compartilhou.")).to_be_visible()
    await share(page, text="Pix de 50")
    await expect(page.get_by_text("Entre para enviar o que você compartilhou.")).to_be_visible()
    await page.reload()
    await enter(page)
    await expect(tray(page)).to_have_count(1)
    await expect(field(page)).to_have_value("Pix de 50")
    assert page.url == f"{casa.site}/#"


@pytest.mark.parametrize("who", ["Ana", "Bruno"])
async def test_who_finds_out_that_they_were_disconnected_keeps_it_and_nobody_else_gets_it(casa, bruno, new_page, who):
    page = await new_page()
    await enter(page)
    await installed(page)
    await field(page).fill("rascunho secreto")
    await stored(page)
    await page.goto(casa.site + "/manifest.webmanifest")  # the app is closed
    await casa.identity.set_login("Ana", PASSWORD)  # which disconnects her devices
    await share(page, file("um.pdf", PIX), text="segredo")
    await expect(page.get_by_text("Entre para enviar o que você compartilhou.")).to_be_visible()
    assert "rascunho" not in await on_the_device(page)
    await page.get_by_label("Login").fill(who)
    await page.get_by_label("Senha").fill(PASSWORD)
    await page.get_by_role("button", name="Entrar").click()
    if who == "Ana":
        await expect(tray(page)).to_have_count(1)
        await expect(field(page)).to_have_value("segredo")
    else:
        await expect(page.get_by_role("alert")).to_have_text(NOT_RECEIVED)
        await expect(tray(page)).to_have_count(0)
        await stored(page)
        assert "segredo" not in await on_the_device(page)


async def test_what_was_shared_goes_when_the_person_logs_out(casa, bruno, new_page):
    page = await new_page()
    await enter(page)
    await installed(page)
    await share(page, file("um.pdf", PIX), text="segredo")
    await expect(tray(page)).to_have_count(1)
    await page.get_by_role("link", name="Ana, sua conta").click()
    await page.get_by_role("button", name="Sair neste aparelho").click()
    await expect(page.get_by_role("button", name="Entrar")).to_be_visible()
    assert await on_the_device(page) == "[]"
    await page.get_by_label("Login").fill("Bruno")
    await page.get_by_label("Senha").fill(PASSWORD)
    await page.get_by_role("button", name="Entrar").click()
    await expect(field(page)).to_have_value("")
    await expect(tray(page)).to_have_count(0)


async def test_what_was_shared_with_nobody_logged_in_is_not_for_who_comes_later(casa, new_page):
    page = await new_page()
    await installed(page)
    await share(page, text="segredo")
    await expect(page.get_by_text("Entre para enviar o que você compartilhou.")).to_be_visible()
    # More than an hour ago.
    await page.evaluate("""() => new Promise(done => {
        const asked = indexedDB.open('nheww');
        asked.onsuccess = () => {
            const store = asked.result.transaction('shared', 'readwrite').objectStore('shared');
            const all = store.getAll();
            all.onsuccess = () => {
                for (const one of all.result) store.put({ ...one, at: one.at - 61 * 60_000 });
            };
            store.transaction.oncomplete = () => { asked.result.close(); done(); };
        };
    })""")
    await enter(page)
    await expect(page.get_by_role("alert")).to_have_text(NOT_RECEIVED)
    await expect(field(page)).to_have_value("")
    await stored(page)
    assert "segredo" not in await on_the_device(page)


async def test_without_internet_it_waits_like_any_other_message(casa, new_page):
    page = await new_page()
    await enter(page)
    await installed(page)
    await casa.stop()
    await share(page, file("um.pdf", PIX), text="Pix de 50")
    await expect(tray(page)).to_have_count(1)
    await stored(page)
    page = await opened_again(page)  # closed before it was sent: it is still being written
    await expect(tray(page)).to_have_count(1)
    await send(page)
    await expect(page.get_by_role("img", name="Esperando para enviar")).to_be_visible()
    await stored(page)
    await casa.start()
    page = await opened_again(page)
    await expect(page.locator("progress, .time [aria-label='Esperando para enviar']")).to_have_count(0, timeout=15_000)
    assert await texts_sent(casa) == ["Pix de 50"]


async def test_before_there_is_a_service_worker_the_person_is_asked_to_share_again(casa, new_page):
    page = await new_page()
    await enter(page)
    await installed(page)
    await page.evaluate("navigator.serviceWorker.getRegistration().then(r => r.unregister())")
    await share(page, file("grande.pdf", b"%PDF-" + b"x" * 200_000))
    await expect(page.get_by_role("alert")).to_have_text(NOT_RECEIVED)
    await installed(page)
    await share(page, file("um.pdf", PIX))
    await expect(tray(page)).to_have_count(1)
    await expect(page.get_by_role("alert")).to_have_count(0)
    assert not casa.files.folder.exists() or list(casa.files.folder.iterdir()) == []


async def test_the_browser_takes_the_manifest(casa, new_page):
    page = await new_page()
    session = await page.context.new_cdp_session(page)
    read = await session.send("Page.getAppManifest")
    target = json.loads(read["data"])["share_target"]
    assert read["errors"] == [] and target["action"] == "/compartilhar"


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("screen", [PHONE, COMPUTER], ids=["phone", "computer"])
async def test_what_sharing_shows_is_accessible(casa, new_page, screen, scheme):
    page = await new_page(**screen, color_scheme=scheme)
    await installed(page)

    async def look(name: str) -> None:
        await page.evaluate(AXE.read_text(encoding="utf-8"))
        found = await page.evaluate("axe.run()")
        assert [(v["id"], [n["html"] for n in v["nodes"]]) for v in found["violations"]] == []
        if SHOTS:
            await page.screenshot(path=f"{SHOTS}/{name}-{screen['viewport']['width']}-{scheme}.png")

    await share(page, file("a.jpg", receipt()), file("comprovante pix.pdf", PIX), text="Pix para a Ronalda")
    await expect(page.get_by_text("Entre para enviar o que você compartilhou.")).to_be_visible()
    await look("login")
    await enter(page)
    await expect(tray(page)).to_have_count(2)
    await look("shared")
    await stored(page)
    await page.goto("about:blank")
    await page.goto(casa.site + SHARED)  # as the program answers when no service worker was there
    await expect(page.get_by_role("alert")).to_have_text(NOT_RECEIVED)
    await look("not-received")
