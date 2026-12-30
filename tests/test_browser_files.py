"""Pictures and documents in the app: choosing, taking, sending and opening them. In a real browser,
like test_browser.py."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

import asyncio
import re
from datetime import UTC, datetime
from pathlib import Path

import pytest
from playwright.async_api import Locator, Page, expect

from nheww.formats import LARGEST_FILE
from nheww.scheduler import Scheduler
from tests.helpers import FakeLLM, say, use
from tests.office import old_office
from tests.pdfs import pdf
from tests.pictures import opened, receipt, upright
from tests.test_browser import (  # noqa: F401
    AXE,
    COMPUTER,
    PHONE,
    bruno,
    casa,
    chromium,
    dev,
    enter,
    field,
    new_page,
    playwright,
    stored,
)
from tests.test_files import send as send_from
from tests.test_installed import installed, opened_again, until
from tests.test_painel_page import open_entry

pytestmark = pytest.mark.browser

LUNCH = {"kind": "expense", "amount": "70.50", "description": "Almoço", "category": "Restaurantes", "counterparty": "Sabor Mineiro", "method": "pix", "receipt": 1}


def file(name: str, data: bytes, mime: str = "") -> dict:
    return {"name": name, "mimeType": mime or ("application/pdf" if name.endswith("pdf") else "image/jpeg"), "buffer": data}


def tray(page: Page) -> Locator:
    return page.get_by_role("list", name="Vai com a mensagem").get_by_role("listitem")


async def choose(page: Page, *files: dict) -> None:
    async with page.expect_file_chooser() as chooser:
        await page.get_by_role("button", name="Anexar foto ou documento").click()
    await (await chooser.value).set_files(list(files), timeout=30_000)  # 25 MB take a while on a busy computer


async def send(page: Page) -> None:
    await page.get_by_role("button", name="Enviar").click()


def on_disk(casa) -> list[Path]:
    return [path for path in casa.files.folder.iterdir() if "small" not in path.name]


async def loaded(picture: Locator) -> None:
    await picture.locator("img").evaluate("e => e.decode()")


@pytest.fixture
def arrived(casa) -> list[bytes]:
    """The files as they left the device, byte by byte."""
    found, receive = [], casa.files.receive

    async def noting(content, **more):
        async def noted():
            data = b""
            async for piece in content:
                data += piece
                yield piece
            found.append(data)

        return await receive(noted(), **more)

    casa.files.receive = noting
    return found


async def test_pictures_and_a_pdf_chosen_together_are_one_message_with_its_note(casa, bruno, new_page):
    page = await new_page()
    await enter(page)
    await choose(page, file("a.jpg", receipt()), file("b.png", receipt("PNG", width=700)), file("fatura.pdf", pdf([["TOTAL 9,00"]])))
    await expect(tray(page)).to_have_count(3)
    await expect(page.get_by_role("button", name="Tirar fatura.pdf")).to_be_visible()
    await page.get_by_role("button", name="Tirar Foto 1").click()
    await expect(tray(page)).to_have_count(2)
    await expect(page.get_by_role("button", name="Tirar Foto 1")).to_be_focused()
    await field(page).fill("mercado de ontem")
    await send(page)
    await expect(tray(page)).to_have_count(0)
    await expect(page.locator("progress, .time [aria-label='Esperando para enviar']")).to_have_count(0)
    [item] = (await bruno.get("/api/conversa")).json()["items"]
    assert item["text"] == "mercado de ontem"
    assert [(f["kind"], f["name"], f["width"]) for f in item["files"]] == [("image", None, 700), ("document", "fatura.pdf", None)]
    await expect(page.get_by_role("button", name="Foto sua, abrir")).to_be_visible()
    await expect(page.get_by_role("link", name=re.compile("Documento fatura.pdf"))).to_be_visible()


async def test_a_picture_is_reduced_upright_and_without_its_place_before_it_leaves_the_device(casa, new_page, arrived):
    page = await new_page()
    await enter(page)
    photo = receipt(width=3000, height=4000, gps=True, orientation=6)
    await choose(page, file("IMG_1.jpg", photo))
    await expect(tray(page)).to_have_count(1)
    async with page.expect_response("**/api/files?chosen"):
        await send(page)
    [data] = arrived
    left = opened(data)
    assert len(data) < len(photo) and left.width * left.height <= 5_010_000 and left.width > 1800
    assert upright(left) and not left.getexif() and b"Exif" not in data


async def test_a_heic_picture_this_browser_cannot_open_is_sent_without_its_place(casa, new_page, arrived):
    page = await new_page()
    await enter(page)
    photo = receipt("HEIF", gps=True)
    assert b"Telefone Inventado" in photo
    await choose(page, file("20261201.heic", photo, "image/heic"))
    await expect(tray(page)).to_have_count(1)
    async with page.expect_response("**/api/files?chosen"):
        await send(page)
    [data] = arrived
    assert b"Telefone Inventado" not in data and not dict(opened(data).getexif()) and upright(opened(data))
    picture = page.get_by_role("button", name="Foto sua, abrir")
    await loaded(picture)  # the program's, which is a JPEG


async def test_what_cannot_be_sent_is_said_and_the_rest_stays(casa, new_page):
    page = await new_page()
    await enter(page)
    await choose(page, file("viagem.mp4", b"\0" * (LARGEST_FILE + 1), "video/mp4"), file("a.jpg", receipt()))
    await expect(page.get_by_role("alert")).to_have_text("Não posso enviar “viagem.mp4”: passa de 25 MB. Envie só a parte que importa, em PDF ou foto.")
    await expect(tray(page)).to_have_count(1)
    # Only the program finds out what each of these is. The rest comes back to be sent without it.
    await choose(page, file("notas.docx", old_office("WordDocument"), "text/plain"), file("conta.pdf", b"%PDF-1.4 nada"))
    await expect(tray(page)).to_have_count(3)
    await field(page).fill("luz")
    await send(page)
    await expect(page.get_by_role("alert")).to_have_text("“notas.docx”: Não leio o formato antigo do Word (.doc). Salve como DOCX ou PDF e envie de novo.")
    await expect(tray(page)).to_have_count(2)
    await expect(field(page)).to_have_value("luz")
    await send(page)
    await expect(page.get_by_role("alert")).to_have_text("“conta.pdf”: Não consegui abrir este PDF. Envie outro arquivo ou uma foto.")
    await expect(tray(page)).to_have_count(1)
    await expect(field(page)).to_have_value("luz")
    await send(page)
    await expect(page.get_by_role("button", name="Foto sua, abrir")).to_be_visible()


async def test_a_text_file_is_sent_shown_and_saved_as_what_it_is(casa, new_page):
    page = await new_page()
    await enter(page)
    assert await page.locator("input[data-for=files]").get_attribute("accept") is None  # the clip offers every file
    data = "Aluguel de dezembro\nR$ 1.200,00 à vista\n".encode("cp1252")
    await choose(page, file("contrato.pdf", data))  # its name is wrong, and so is its type
    await expect(page.get_by_role("button", name="Tirar contrato.pdf")).to_be_visible()
    await send(page)
    sent = page.get_by_role("link", name=re.compile("Documento contrato.txt"))
    await expect(sent).to_contain_text("Arquivo de texto, 1 KB")
    async with page.expect_download() as download:
        await sent.click()
    saved = await download.value
    assert saved.suggested_filename == "contrato.txt" and Path(await saved.path()).read_bytes() == data


async def test_what_was_sent_without_a_connection_survives_closing_the_app_and_arrives_once(casa, bruno, new_page):
    page = await new_page()
    await enter(page)
    await installed(page)
    await page.context.set_offline(True)
    await choose(page, file("a.jpg", receipt()), file("b.jpg", receipt(width=500)))
    await expect(tray(page)).to_have_count(2)
    await send(page)
    await expect(page.get_by_role("img", name="Esperando para enviar")).to_be_visible()
    await stored(page)
    page = await opened_again(page)
    await expect(page.get_by_role("button", name="Foto 2 de 2 sua, abrir")).to_be_visible()

    # Back, and the answer to the first attempt gets lost.
    lost = 0

    async def lose_the_first(route):
        nonlocal lost
        lost += 1
        if lost == 1:
            await route.fetch()
            await route.abort()
        else:
            await route.continue_()

    await page.route("**/api/conversa", lambda route: lose_the_first(route) if route.request.method == "POST" else route.continue_())
    await page.context.set_offline(False)
    await expect(page.locator("progress, .time [aria-label='Esperando para enviar']")).to_have_count(0, timeout=15_000)
    items = (await bruno.get("/api/conversa")).json()["items"]
    assert [len(item["files"]) for item in items] == [2] and len(on_disk(casa)) == 2


async def test_how_much_was_sent_is_shown_and_a_file_that_arrived_is_not_sent_again(casa, new_page):
    page = await new_page()
    await enter(page)
    uploads = 0
    held = asyncio.Event()

    async def hold_the_second(route):
        nonlocal uploads
        uploads += 1
        if uploads == 2:
            await held.wait()
            return await route.abort()
        await route.continue_()

    await page.route("**/api/files?chosen", hold_the_second)
    await choose(page, file("a.jpg", receipt()), file("b.jpg", receipt(width=500)))
    await expect(tray(page)).to_have_count(2)
    await send(page)
    bar = page.get_by_role("progressbar", name="Enviando")
    await expect(bar).to_be_visible()
    await until(page, "document.querySelector('progress')?.value > 0.3")
    held.set()
    await expect(page.locator("progress, .time [aria-label='Esperando para enviar']")).to_have_count(0, timeout=10_000)
    assert uploads == 3 and len(on_disk(casa)) == 2


async def test_a_file_the_program_no_longer_has_is_sent_again_with_its_message(casa, new_page):
    page = await new_page()
    await enter(page)
    tries = 0

    async def erase_it_first(route):
        nonlocal tries
        if route.request.method == "POST":
            tries += 1
            if tries == 1:  # as after a day in which the message did not get through
                casa.pass_time(days=2)
                await casa.files.tidy()
                assert on_disk(casa) == []
        await route.continue_()

    await page.route("**/api/conversa", erase_it_first)
    await choose(page, file("a.jpg", receipt()))
    await expect(tray(page)).to_have_count(1)
    await send(page)
    await expect(page.locator("progress, .time [aria-label='Esperando para enviar']")).to_have_count(0, timeout=10_000)
    assert tries == 2 and len(on_disk(casa)) == 1
    [item] = await casa.store.conversa()
    assert item["files"][0]["kept"]


async def test_the_receipt_opens_from_its_lancamento_and_large(casa, bruno, new_page):
    casa.llm = FakeLLM()
    await casa.restart()
    bruno = await casa.logged_in("Bruno")
    casa.llm.queue(use(("record_transaction", LUNCH)), say("-"))
    await send_from(bruno, receipt(width=500, height=3000))
    await casa.engine.idle()
    page = await new_page()
    await enter(page)
    await page.get_by_role("button", name="Registrado Sabor Mineiro").click()
    picture = page.get_by_role("button", name="Comprovante, abrir")
    await loaded(picture)
    await picture.click()
    large = page.get_by_role("dialog", name="Comprovante").get_by_role("img", name="Comprovante")
    await expect(large).to_be_visible()
    assert await large.evaluate("e => e.decode().then(() => e.naturalHeight)") == 3000
    assert (await large.bounding_box())["width"] == 390  # as wide as the screen: it scrolls
    await page.keyboard.press("Escape")
    await expect(page.get_by_role("dialog")).to_have_count(0)
    await expect(picture).to_be_focused()


async def test_the_receipt_opens_from_the_lists_of_the_painel_too(casa, bruno, new_page):
    casa.llm = FakeLLM()
    await casa.restart()
    bruno = await casa.logged_in("Bruno")
    casa.llm.queue(use(("record_transaction", LUNCH)), say("-"))
    await send_from(bruno, receipt())
    await casa.engine.idle()
    page = await new_page()
    await enter(page)
    await page.goto(f"{casa.site}/#/painel/2026-12/spending")
    item = await open_entry(page, "Sabor Mineiro")
    picture = item.get_by_role("button", name="Comprovante, abrir")
    await loaded(picture)
    await picture.click()
    await expect(page.get_by_role("dialog", name="Comprovante").get_by_role("img", name="Comprovante")).to_be_visible()
    await page.keyboard.press("Escape")
    await expect(page.get_by_role("dialog")).to_have_count(0)
    await expect(picture).to_be_focused()  # still in the list


async def test_after_a_restore_without_files_each_says_that_it_is_no_longer_there(casa, bruno, new_page):
    casa.llm = FakeLLM()
    await casa.restart()
    bruno = await casa.logged_in("Bruno")
    casa.llm.queue(use(("record_transaction", LUNCH)), say("-"), say("ok"))
    await send_from(bruno, receipt())
    await casa.engine.idle()
    await send_from(bruno, pdf([["TOTAL 9,00"]]), key="2", name="fatura.pdf")
    await casa.engine.idle()
    for path in on_disk(casa):
        path.unlink()
        await casa.store.forget_file(path.name)  # what restore.py does with each that no copy has
    page = await new_page()
    await enter(page)
    await expect(page.get_by_text("Esta foto não está mais no nheww")).to_have_count(1)
    await expect(page.get_by_text("Este documento não está mais no nheww")).to_have_count(1)
    await page.get_by_role("button", name="Registrado Sabor Mineiro").click()
    await expect(page.get_by_text("Esta foto não está mais no nheww")).to_have_count(2)  # in its lançamento too
    await expect(page.get_by_text("não carregou")).to_have_count(0)
    await expect(page.get_by_role("alert")).to_have_count(0)


async def test_a_receipt_that_was_erased_says_so_where_it_was_and_in_its_quote(casa, new_page):
    casa.llm = FakeLLM()
    await casa.restart()
    page = await new_page()
    await enter(page)
    casa.llm.queue(use(("record_transaction", LUNCH)), say("-"))
    await choose(page, file("a.jpg", receipt()))
    await expect(tray(page)).to_have_count(1)
    await field(page).fill("almoço")
    await send(page)
    await page.get_by_role("button", name="Registrado Sabor Mineiro").click()
    await expect(page.get_by_role("button", name="Comprovante, abrir")).to_be_visible()
    [message, *_] = await casa.store.conversa()
    ana = await casa.logged_in()
    await ana.post("/api/conversa", json={"key": "message-q", "text": "guardou?", "reply_to": message["id"]})
    quote = page.get_by_role("button", name="Em resposta a Você")
    await expect(quote).to_contain_text("Foto: almoço")

    await page.get_by_role("button", name="Excluir").click()
    await page.get_by_role("alertdialog").get_by_role("button", name="Excluir").click()
    await expect(page.get_by_role("button", name="Restaurar")).to_be_visible()
    await expect(page.get_by_role("button", name="Comprovante, abrir")).to_be_visible()  # until it is final
    await Scheduler(casa.engine.settings, casa.store, casa.engine, casa.files).tick(datetime(2027, 2, 1, tzinfo=UTC))
    # The page that sent it has the picture itself, and does not show it either.
    await expect(page.get_by_text("Comprovante apagado com o lançamento")).to_be_visible()
    await expect(page.get_by_role("button", name=re.compile("Foto sua|Comprovante, abrir"))).to_have_count(0)
    await expect(quote).to_contain_text("Comprovante apagado: almoço")


async def test_only_the_latest_pictures_that_were_sent_stay_in_memory(casa, new_page):
    page = await new_page()
    await enter(page)
    for n in range(3):
        await choose(page, *(file(f"{n}{m}.jpg", receipt(width=300 + 10 * n + m)) for m in range(4)))
        await expect(tray(page)).to_have_count(4)
        await send(page)
        await expect(page.locator(".message .picture")).to_have_count(4 * (n + 1))
        await expect(page.locator("progress, .time [aria-label='Esperando para enviar']")).to_have_count(0, timeout=10_000)
    pictures = page.locator(".message .picture img")
    await expect(pictures.first).to_have_attribute("src", re.compile("^/api/files/"))
    from_here = await pictures.evaluate_all("all => all.map(e => e.src.startsWith('blob:'))")
    assert from_here == [False] * 4 + [True] * 8


async def test_a_pdf_is_saved_by_the_browser(casa, bruno, new_page):
    data = pdf([["TOTAL 9,00"]])
    await send_from(bruno, data, name="fatura de dezembro.pdf")
    page = await new_page()
    await enter(page)
    async with page.expect_download() as download:
        await page.get_by_role("link", name=re.compile("fatura de dezembro.pdf")).click()
    saved = await download.value
    assert saved.suggested_filename == "fatura de dezembro.pdf" and Path(await saved.path()).read_bytes() == data


# --- the camera -----------------------------------------------------------------------------------


async def with_camera(page: Page, answer: str) -> None:
    """The browser of the tests has no camera: this is what asking for one answers."""
    await page.add_init_script(f"navigator.mediaDevices.getUserMedia = async () => {{ {answer} }}")
    await page.reload()


DRAWN = """
const seen = document.createElement('canvas');
[seen.width, seen.height] = [1920, 1080];
const pen = seen.getContext('2d');
setInterval(() => { pen.fillStyle = 'white'; pen.fillRect(0, 0, 1920, 1080); }, 20);
window.camera = seen.captureStream(30);
return window.camera;"""


async def test_a_computer_takes_a_picture_in_the_page(casa, new_page):
    page = await new_page(**COMPUTER)
    await with_camera(page, DRAWN)
    await enter(page)
    await page.get_by_role("button", name="Fotografar um comprovante").click()
    await page.get_by_role("button", name="Tirar foto").click()
    await expect(page.get_by_role("dialog")).to_have_count(0)
    await page.wait_for_function("window.camera.getTracks()[0].readyState === 'ended'")  # its light is off
    await expect(tray(page)).to_have_count(1)
    await send(page)
    await expect(page.get_by_role("button", name="Foto sua, abrir")).to_be_visible()


async def test_a_refused_camera_is_explained_and_the_rest_works(casa, new_page):
    page = await new_page(**COMPUTER)
    await with_camera(page, "throw new DOMException('', 'NotAllowedError')")
    await enter(page)
    await page.get_by_role("button", name="Fotografar um comprovante").click()
    await expect(page.get_by_role("alert")).to_contain_text("Para permitir, clique no ícone ao lado do endereço")
    await page.get_by_role("button", name="Fechar", exact=True).click()
    await choose(page, file("a.jpg", receipt()))
    await expect(tray(page)).to_have_count(1)


async def test_a_phone_uses_its_camera_app_for_pictures_only_and_says_how_to_allow_it(casa, new_page):
    android = "Mozilla/5.0 (Linux; Android 16; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/159.0.0.0 Mobile Safari/537.36"
    page = await new_page(**PHONE, user_agent=android)
    await page.add_init_script("Object.defineProperty(HTMLInputElement.prototype, 'capture', {value: ''})")
    await page.reload()
    await enter(page)
    button = page.get_by_role("button", name="Fotografar um comprovante")
    async with page.expect_file_chooser() as chooser:
        await button.click()
    camera = await chooser.value
    assert await camera.element.get_attribute("capture") == "environment" and await camera.element.get_attribute("accept") == "image/*"
    # Android gave the page nothing, and the camera never covered it.
    await camera.element.evaluate("e => e.dispatchEvent(new Event('cancel'))")
    await expect(page.get_by_role("alert")).to_contain_text("abra as Configurações do Android")
    async with page.expect_file_chooser() as chooser:
        await button.click()
    await (await chooser.value).set_files(file("a.jpg", receipt()))
    await expect(page.get_by_role("alert")).to_have_count(0)
    await expect(tray(page)).to_have_count(1)


# --- how it looks ---------------------------------------------------------------------------------


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("screen", [PHONE, COMPUTER], ids=["phone", "computer"])
async def test_the_files_are_accessible(casa, bruno, new_page, screen, scheme):
    casa.llm = FakeLLM()
    await casa.restart()
    bruno = await casa.logged_in("Bruno")
    casa.llm.queue(use(("record_transaction", LUNCH)), say("-"), say("ok"), say("ok"))
    await send_from(bruno, receipt(height=900), text="almoço de hoje")
    await casa.engine.idle()
    await send_from(bruno, receipt(width=700), receipt(width=500, height=2500), pdf([["TOTAL 9,00"]]), key="2", name="Fatura do cartão de dezembro.pdf")
    await casa.engine.idle()
    page = await new_page(**screen, color_scheme=scheme)
    await enter(page)
    await page.get_by_role("button", name="Registrado Sabor Mineiro").click()
    await choose(page, file("a.jpg", receipt()), file("conta de luz.pdf", pdf([["TOTAL 9,00"]])))
    await expect(tray(page)).to_have_count(2)
    await page.evaluate(AXE.read_text(encoding="utf-8"))

    async def look() -> None:
        found = await page.evaluate("axe.run()")
        assert [(v["id"], [n["html"] for n in v["nodes"]]) for v in found["violations"]] == []

    await look()
    await page.locator(".messages").evaluate("e => { e.scrollTop = 0 }")
    await look()
    await page.get_by_role("button", name="Foto de Bruno, abrir").click()
    await expect(page.get_by_role("dialog").get_by_role("img")).to_be_visible()
    await look()
    await page.keyboard.press("Escape")
    await page.get_by_role("button", name="Excluir").click()
    await page.get_by_role("alertdialog").get_by_role("button", name="Excluir").click()
    await expect(page.get_by_role("button", name="Restaurar")).to_be_visible()
    await Scheduler(casa.engine.settings, casa.store, casa.engine, casa.files).tick(datetime(2027, 2, 1, tzinfo=UTC))
    await expect(page.get_by_text("Comprovante apagado com o lançamento")).to_be_visible()
    await look()
