"""Files that a person shares from the other apps of an iPhone, through their atalho: what the iPhone sends
and is told, and what the app and the others of the casa see of it."""

from __future__ import annotations

import asyncio
import hashlib
import unicodedata
from pathlib import Path

import httpx
import pytest

from nheww.engine import MSG_ERROR, MSG_LIMIT
from nheww.formats import LARGEST_FILE, TOO_LARGE
from nheww.llm import OutOfCredits
from tests.helpers import rows_with, say, use
from tests.over_http import ana  # noqa: F401 - fixtures
from tests.pdfs import pdf
from tests.phones import PASSWORD, Casa
from tests.pictures import GPS, opened, receipt, upright
from tests.test_files import casa, on_disk, recorded, send, upload  # noqa: F401

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

# As Atalhos calls itself.
SHORTCUTS = "BackgroundShortcutRunner/4042.0.2.2 CFNetwork/3860.200.71 Darwin/25.1.0"
PIX = pdf([["PIX ENVIADO", "Sabor Mineiro", "R$ 45,00"]])


async def new_code(phone: httpx.AsyncClient) -> str:
    answer = await phone.post("/api/atalho")
    assert answer.status_code == 201, answer.text
    return answer.json()["code"]


def iphone(casa: Casa, code: str | None, **where) -> httpx.AsyncClient:
    """The iPhone's Atalhos: no cookie, no page it came from, and the code."""
    phone = casa.phone(SHORTCUTS, **where)
    del phone.headers["origin"]
    if code is not None:
        phone.headers["authorization"] = code
    return phone


def form(data: bytes, text: str | None = "", name: str | None = "comprovante.pdf", *, field: str = "arquivo", text_first: bool = False) -> dict:
    """What it sends: the names as they are, in UTF-8, and no name at all for what has none."""
    boundary = "Boundary-7D6C"
    called = "" if name is None else f'; filename="{name}"'
    file = f'Content-Disposition: form-data; name="{field}"{called}\r\nContent-Type: application/octet-stream\r\n\r\n'.encode() + data
    parts = [file] if text is None else [file, f'Content-Disposition: form-data; name="texto"\r\n\r\n{text}'.encode()]
    if text_first:
        parts.reverse()
    body = b"".join(b"--" + boundary.encode() + b"\r\n" + part + b"\r\n" for part in parts) + f"--{boundary}--\r\n".encode()
    return {"content": body, "headers": {"content-type": f"multipart/form-data; boundary={boundary}"}}


async def share(phone: httpx.AsyncClient, data: bytes = PIX, text: str | None = "", **more) -> httpx.Response:
    return await phone.post("/atalho", **form(data, text, **more))


async def messages(casa: Casa) -> list[dict]:
    return [item for item in await casa.store.conversa() if item["direction"] == "in"]


async def shown(phone: httpx.AsyncClient) -> list[dict]:
    """The messages of people, as the app has them."""
    return [item for item in (await phone.get("/api/conversa")).json()["items"] if item["author"]]


async def test_a_file_that_is_shared_is_a_message_like_one_from_the_app(casa, ana):
    code = await new_code(ana)
    casa.llm.queue(say("ok"), say("ok"))
    answer = await share(iphone(casa, code), text="almoço de domingo")
    assert (answer.status_code, answer.text) == (200, "Recebido")
    assert answer.headers["content-type"] == "text/plain; charset=utf-8"
    await casa.engine.idle()
    assert "almoço de domingo" in casa.llm.last_context and "Sabor Mineiro" in casa.llm.last_context

    await send(ana, PIX, text="almoço de domingo", name="comprovante.pdf")
    through, from_app = await shown(ana)
    own = {"id", "changed", "key", "files"}
    assert {k: v for k, v in through.items() if k not in own} == {k: v for k, v in from_app.items() if k not in own}
    assert {k: v for k, v in through["files"][0].items() if k != "id"} == {k: v for k, v in from_app["files"][0].items() if k != "id"}


async def test_everything_that_is_done_with_a_message_works_with_it(casa, ana):
    bruno = await with_bruno(casa)
    casa.llm.queue(say("ok"))
    assert (await share(iphone(casa, await new_code(ana)), text="almoço de domingo")).text == "Recebido"
    await casa.engine.idle()
    [message] = await shown(bruno)
    assert message["author"]["name"] == "Ana" and message["files"][0]["until"] == "2027-06-01"
    # It is not read by Ana because she sent it: nobody saw the conversa yet.
    assert (await bruno.get("/api/conversa")).json()["reached"] == []
    assert (await bruno.post("/api/conversa/reached", json={"delivered": message["id"], "read": message["id"]})).status_code == 204
    found = (await bruno.post("/api/conversa/search", json={"words": "almoço domingo", "before": None})).json()
    assert [one["place"] for one in found["results"]] == [message["id"]]
    assert (await bruno.get(f"/api/files/{message['files'][0]['id']}")).content == PIX

    assert (await ana.post("/api/conversa/delete", json={"place": message["id"]})).status_code == 200
    await casa.files.tidy(casa.now)
    assert on_disk(casa) == [] and rows_with(casa.db, "domingo", "comprovante", "Sabor") == []


async def with_bruno(casa: Casa) -> httpx.AsyncClient:
    await casa.identity.set_login("Bruno", PASSWORD)
    return await casa.logged_in("Bruno")


async def test_the_others_are_notified_of_what_came_of_it_as_always(casa, ana):
    await casa.identity.set_login("Bruno", PASSWORD)
    _, browser = await casa.notified_phone("Bruno")
    casa.llm.queue(say("Esse Pix para a Sabor Mineiro foi de quê?"))
    await share(iphone(casa, await new_code(ana)))
    await casa.notify()
    through = browser.told
    browser.got.clear()
    casa.llm.queue(say("Esse Pix para a Sabor Mineiro foi de quê?"))
    await send(ana, pdf([["PIX ENVIADO", "Sabor Mineiro", "R$ 46,00"]]), key="2", name="comprovante.pdf")
    await casa.notify()
    assert through == browser.told


# --- what an iPhone sends -------------------------------------------------------------------------


async def test_a_photo_arrives_upright_and_without_where_it_was_taken(casa, ana):
    casa.llm.queue(say("ok"))
    photo = receipt("HEIF", gps=True, orientation=6)
    assert GPS in opened(photo).getexif()
    await share(iphone(casa, await new_code(ana)), photo, name="IMG_2041.HEIC")
    [message] = await shown(ana)
    [file] = message["files"]
    assert (file["kind"], file["name"], file["width"], file["height"]) == ("image", None, 600, 800)
    for data in ((await ana.get(f"/api/files/{file['id']}")).content, *(path.read_bytes() for path in casa.files.folder.iterdir())):
        assert not opened(data).getexif() and b"Telefone" not in data and upright(opened(data))
    await casa.engine.idle()
    assert upright(opened(casa.llm.images[0]))


@pytest.mark.parametrize(
    ("sent", "kept"),
    [
        (unicodedata.normalize("NFD", "Comprovante São João.pdf"), "Comprovante São João.pdf"),
        ("../../etc/fatura\u202e.html", ".._.._etc_fatura_.html.pdf"),
        ('o \\"meu\\" pix.pdf', "o _meu_ pix.pdf"),
        ("", None),
        (None, None),
        ("Comprovante", "Comprovante.pdf"),
    ],
)
async def test_the_name_of_a_file(casa, ana, sent, kept):
    casa.llm.queue(say("ok"))
    assert (await share(iphone(casa, await new_code(ana)), name=sent)).text == "Recebido"
    [message] = await shown(ana)
    [file] = message["files"]
    assert file["name"] == kept
    assert (await ana.get(f"/api/files/{file['id']}")).content == PIX


@pytest.mark.parametrize("more", [{"text": None}, {"text": " \r\n "}, {"text": "", "text_first": True}, {"text": "", "field": "Arquivo "}])
async def test_the_text_can_be_left_empty_or_out(casa, ana, more):
    casa.llm.queue(say("ok"))
    assert (await share(iphone(casa, await new_code(ana)), **more)).text == "Recebido"
    [message] = await shown(ana)
    assert message["text"] == "" and len(message["files"]) == 1


async def test_the_text_comes_before_the_file_or_after_it_in_pieces_of_any_size(casa, ana):
    casa.llm.queue(say("ok"), say("ok"))
    phone = iphone(casa, await new_code(ana))
    for first in (True, False):
        sent = form(PIX, "pão de açúcar 🥐\r\ne café", text_first=first)

        async def slowly(body: bytes = sent["content"]):
            for at in range(0, len(body), 7):
                yield body[at : at + 7]

        assert (await phone.post("/atalho", content=slowly(), headers=sent["headers"])).text == "Recebido"
        casa.pass_time(hours=1)
    assert [message["text"] for message in await shown(ana)] == ["pão de açúcar 🥐\ne café"] * 2


async def test_several_files_are_one_message_each_with_the_same_text(casa, ana):
    casa.llm.queue(*[say("ok")] * 3)
    phone = iphone(casa, await new_code(ana))
    for n in range(3):
        assert (await share(phone, receipt(width=600 + n), "da viagem")).text == "Recebido"
    assert [(message["text"], len(message["files"])) for message in await shown(ana)] == [("da viagem", 1)] * 3


ALREADY = "Já recebi este arquivo agora há pouco."


async def test_the_same_file_again_within_minutes_is_one_message_and_said_so(casa, ana):
    """The iPhone may send a request again by itself, a person shares again after an error, and Atalhos was seen
    sending the first photo of several every time."""
    casa.llm.respond = lambda messages: asyncio.sleep(0, say("ok"))
    phone = iphone(casa, await new_code(ana))
    answers = await asyncio.gather(*(share(phone, text="almoço") for _ in range(3)))
    assert sorted((answer.status_code, answer.text) for answer in answers) == [(200, ALREADY), (200, ALREADY), (200, "Recebido")]
    casa.pass_time(minutes=9)
    assert (await share(phone, text="almoço")).text == ALREADY
    await casa.engine.idle()
    [message] = await shown(ana)
    assert len(casa.llm.requests) == 1

    assert (await share(phone, text="almoço de domingo")).text == "Recebido"  # what they add is not lost
    assert (await ana.post("/api/conversa/delete", json={"place": message["id"]})).status_code == 200
    assert (await share(phone, text="almoço")).text == "Recebido"
    casa.pass_time(minutes=11)
    assert (await share(phone, text="almoço")).text == "Recebido"
    assert len(await messages(casa)) == 4


LUNCH = {"kind": "expense", "amount": 45, "description": "Almoço", "counterparty": "Sabor Mineiro", "category": "Restaurantes", "method": "pix"}
RECORDS = use(("record_transaction", LUNCH))


async def last_said(casa: Casa) -> str:
    return [item["text"] for item in await casa.store.conversa() if item["direction"] == "out" and item["text"]][-1]


@pytest.mark.parametrize("turns", [[RuntimeError("503")], [RECORDS, RuntimeError("503")]], ids=["nothing saved", "something saved"])
async def test_a_file_nheww_failed_on_can_be_shared_again_at_once(casa, ana, turns):
    phone = iphone(casa, await new_code(ana))
    casa.llm.queue(*turns)
    assert (await share(phone)).text == "Recebido"
    await casa.engine.idle()
    assert MSG_ERROR in await last_said(casa)
    casa.llm.queue(say("Agora deu."))
    assert (await share(phone)).text == "Recebido"
    await casa.engine.idle()
    assert await last_said(casa) == "Agora deu." and len(await messages(casa)) == 2
    assert (await share(phone)).text == ALREADY  # this one was handled


async def test_a_photo_that_could_not_be_read_can_be_shared_again_at_once(casa, ana):
    phone, casa.llm.perception_error = iphone(casa, await new_code(ana)), RuntimeError("503")
    await share(phone, receipt())
    await casa.engine.idle()
    casa.llm.perception_error = None
    casa.llm.queue(say("ok"))
    assert (await share(phone, receipt())).text == "Recebido"


async def test_a_file_that_nheww_did_not_look_at_can_be_shared_again_at_once(casa, ana):
    phone = iphone(casa, await new_code(ana))
    casa.engine.settings.daily_run_limit = 0
    await share(phone)
    await casa.engine.idle()
    assert await last_said(casa) == MSG_LIMIT
    casa.engine.settings.daily_run_limit = 100
    casa.llm.queue(say("ok"))
    assert (await share(phone)).text == "Recebido"


async def test_a_file_that_waits_for_credits_is_not_taken_twice(casa, ana):
    phone = iphone(casa, await new_code(ana))
    casa.llm.queue(OutOfCredits("out"))
    await share(phone)
    await casa.engine.idle()
    assert (await share(phone)).text == ALREADY


async def test_a_photo_that_was_sent_from_the_app_is_recognised(casa, ana):
    """The app makes it smaller, and says the hash of what was chosen."""
    photo = receipt("HEIF", width=1200, height=1600)
    await recorded(casa, ana, receipt(), original=hashlib.sha256(photo).hexdigest())
    casa.llm.queue(say("ok"))
    await share(iphone(casa, await new_code(ana)), photo, name="IMG_2041.HEIC")
    await casa.engine.idle()
    assert "already sent before. Entries already made from it: #1" in casa.llm.last_context


@pytest.mark.parametrize("kind", ["application/pdf", "image/heic", "application/octet-stream", None])
async def test_the_bare_file_is_taken_too(casa, ana, kind):
    """For a shortcut whose form would send the wrong photo: the name and the text are in the address then."""
    casa.llm.queue(say("ok"))
    params = {"nome": "Comprovante São João.pdf", "texto": "pão de açúcar"} if kind else {}
    headers = {"content-type": kind} if kind else {}
    answer = await iphone(casa, await new_code(ana)).post("/atalho", content=PIX, params=params, headers=headers)
    assert (answer.status_code, answer.text) == (200, "Recebido")
    [message] = await shown(ana)
    assert (message["text"], message["files"][0]["name"]) == (("pão de açúcar", "Comprovante São João.pdf") if kind else ("", None))


async def test_a_bare_file_is_refused_like_one_in_a_form(casa, ana):
    phone = iphone(casa, await new_code(ana))
    answer = await phone.post("/atalho", content=b"PK\x03\x04" + bytes(3000), params={"nome": "fotos.zip"})
    assert (answer.status_code, answer.text) == (415, "Não recebi “fotos.zip”. Não abro arquivos compactados. Descompacte e envie o que está dentro.")
    assert (await phone.post("/atalho", content=PIX, params={"texto": "a" * 10_001})).status_code == 422
    assert await messages(casa) == [] and on_disk(casa) == []


# --- what is not taken ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("data", "name", "status", "told"),
    [
        (b"PK\x03\x04" + bytes(3000), "fotos.zip", 415, "Não recebi “fotos.zip”. Não abro arquivos compactados. Descompacte e envie o que está dentro."),
        (b"\0\0\0\x18ftypM4A " + bytes(9000), "nota.m4a", 415, "Não recebi “nota.m4a”. Não escuto áudios de outros apps. Abra o nheww e grave pelo microfone, ou escreva."),
        (b"%PDF-1.7 nada", None, 422, "Não recebi o arquivo. Não consegui abrir este PDF. Envie outro arquivo ou uma foto."),
        (b"", "vazio.pdf", 415, "Não recebi “vazio.pdf”. Este arquivo está vazio. Veja se é o certo e envie de novo."),
        (b"%PDF-" + bytes(LARGEST_FILE), "livro.pdf", 413, "Não recebi “livro.pdf”. O arquivo passa de 25 MB, o máximo que aceito. Envie só a parte que importa, em PDF ou foto."),
    ],
)
async def test_the_iphone_shows_why_a_file_was_not_taken_and_nothing_of_it_stays(casa, ana, data, name, status, told):
    answer = await share(iphone(casa, await new_code(ana)), data, "segredo", name=name)
    assert (answer.status_code, answer.text) == (status, told)
    assert on_disk(casa) == [] and rows_with(casa.db, "segredo") == [] and await messages(casa) == []


async def test_what_is_no_file_says_what_to_look_at(casa, ana):
    phone = iphone(casa, await new_code(ana))
    whole = form(PIX)
    only_text = form(b"oi", None, None, field="texto")
    for sent in (
        only_text,
        {"data": {"texto": "oi"}},  # a form without any file, as Atalhos is said to send it
        {"content": b"nada", "headers": whole["headers"]},
        {"content": whole["content"][:-20], "headers": whole["headers"]},  # cut
        {"content": b"", "headers": {"content-type": "multipart/form-data"}},
        {"content": whole["content"], "headers": {"content-type": "multipart/form-data; boundary=" + "x" * 300}},
    ):
        answer = await phone.post("/atalho", **sent)
        assert answer.text.startswith("Não recebi nenhum arquivo.") and answer.status_code in (400, 422)
    assert await messages(casa) == []


async def test_a_text_that_is_too_long_is_said_so(casa, ana):
    answer = await share(iphone(casa, await new_code(ana)), text="a" * 10_001)
    assert (answer.status_code, answer.text) == (422, "O texto ficou comprido demais. Compartilhe de novo com um texto menor.")
    assert await messages(casa) == []


# --- what is left on the disk by a request that comes to nothing ------------------------------------


def several(*files: bytes, text: str | None = None) -> dict:
    """More than one file in a form, which a shortcut without the repetition sends."""
    bodies = [form(data, None)["content"].removesuffix(b"--Boundary-7D6C--\r\n") for data in files]
    if text is not None:
        bodies.append(form(text.encode(), None, None, field="texto")["content"].removesuffix(b"--Boundary-7D6C--\r\n"))
    return {"content": b"".join(bodies) + b"--Boundary-7D6C--\r\n", "headers": form(b"")["headers"]}


@pytest.mark.parametrize("first", [PIX, receipt()], ids=["document", "photo"])
async def test_a_request_that_is_refused_midway_leaves_no_file(casa, ana, first):
    phone = iphone(casa, await new_code(ana))
    for sent, status in (
        (several(first, b"PK\x03\x04" + bytes(3000)), 415),
        (several(first, text="a" * 10_001), 422),
        ({**several(first), "content": several(first)["content"][:-20] + b"x"}, 400),
    ):
        assert (await phone.post("/atalho", **sent)).status_code == status
        assert on_disk(casa) == [] and casa.db.value("SELECT count(*) FROM files") == 0


async def test_a_request_whose_atalho_is_cancelled_midway_leaves_no_file(casa, ana):
    phone, sent = iphone(casa, await new_code(ana)), several(PIX, receipt())

    async def body():
        yield sent["content"][:-20]
        await ana.delete("/api/atalho")
        yield sent["content"][-20:]

    assert (await phone.post("/atalho", content=body(), headers=sent["headers"])).status_code == 401
    assert on_disk(casa) == []


async def test_a_connection_that_drops_leaves_no_file(casa, ana):
    code, sent = await new_code(ana), several(PIX, receipt())
    for pieces in ([sent["content"][:-20]], [sent["content"][:300]]):
        asked = [{"type": "http.request", "body": piece, "more_body": True} for piece in pieces] + [{"type": "http.disconnect"}]

        async def receive(asked=asked):
            return asked.pop(0) if asked else {"type": "http.disconnect"}

        async def answer(message):
            pass

        headers = [(b"authorization", code.encode()), (b"content-type", sent["headers"]["content-type"].encode()), (b"host", b"nheww.test")]
        scope = {"type": "http", "method": "POST", "path": "/atalho", "raw_path": b"/atalho", "query_string": b"", "scheme": "https", "http_version": "1.1", "headers": headers, "client": ("203.0.113.7", 1), "server": ("nheww.test", 443), "root_path": ""}
        try:
            await casa.app(scope, receive, answer)
        except Exception as exc:
            assert "Disconnect" in type(exc).__name__  # noqa: PT017
        assert on_disk(casa) == [] and await messages(casa) == []


async def test_a_request_that_is_stopped_while_it_is_written_down_leaves_no_file(casa, ana):
    phone, keep = iphone(casa, await new_code(ana)), casa.store.keep_file
    reached = asyncio.Event()

    async def kept(*args):
        await keep(*args)
        reached.set()

    casa.store.keep_file = kept
    task = asyncio.create_task(share(phone))
    await reached.wait()
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert on_disk(casa) == [] and casa.db.value("SELECT count(*) FROM files") == 0


async def test_a_refused_request_takes_no_file_that_something_else_has(casa, ana):
    """The same content is the same file: the app sends it first, and the message that has it a moment later."""
    phone = iphone(casa, await new_code(ana))
    broken = several(PIX, b"PK\x03\x04" + bytes(3000))
    before = (await upload(ana, PIX)).json()["file"]
    assert (await phone.post("/atalho", **broken)).status_code == 415
    assert on_disk(casa) == [before]

    # And the other way around: it comes from the app while the iPhone is still sending.
    other = pdf([["OUTRO"]])
    sent = several(other, b"PK\x03\x04" + bytes(3000))

    async def body():
        at = sent["content"].index(b"PK\x03\x04")
        yield sent["content"][:at]
        assert (await upload(ana, other)).status_code == 200
        yield sent["content"][at:]

    assert (await phone.post("/atalho", content=body(), headers=sent["headers"])).status_code == 415
    assert len(on_disk(casa)) == 2


async def test_two_requests_with_the_same_file_that_are_both_refused_leave_nothing(casa, ana):
    phone, sent = iphone(casa, await new_code(ana)), several(PIX, b"PK\x03\x04" + bytes(3000))
    inside, go_on = [asyncio.Event(), asyncio.Event()], asyncio.Event()

    async def body(there):
        at = sent["content"].index(b"PK\x03\x04")
        yield sent["content"][:at]
        there.set()
        await go_on.wait()
        yield sent["content"][at:]

    waiting = [asyncio.create_task(phone.post("/atalho", content=body(there), headers=sent["headers"])) for there in inside]
    await asyncio.wait_for(asyncio.gather(*(there.wait() for there in inside)), 10)
    assert len([name for name in on_disk(casa) if not name.endswith(".part")]) == 1
    go_on.set()
    assert {answer.status_code for answer in await asyncio.gather(*waiting)} == {415}
    assert on_disk(casa) == []


async def test_the_limit_of_the_day_stops_a_request_before_its_file_is_written(casa, ana, monkeypatch):
    monkeypatch.setattr("nheww.web.atalho.A_DAY", 1)
    casa.llm.respond = lambda messages: asyncio.sleep(0, say("ok"))
    phone = iphone(casa, await new_code(ana))
    assert (await share(phone)).text == "Recebido"
    there = on_disk(casa)
    # It could be the same one, until it was read. Then it goes.
    assert (await share(phone, pdf([["OUTRO"]]))).status_code == 429
    assert on_disk(casa) == there
    assert (await share(phone)).text == ALREADY and on_disk(casa) == there
    casa.pass_time(minutes=11)
    monkeypatch.setattr(casa.files, "receive", None)  # nothing is written from here on
    assert (await share(phone)).status_code == 429


async def test_what_is_refused_is_read_to_its_end_but_not_for_ever(casa, ana):
    """An iPhone that is cut off while it sends may not show the answer."""
    phone, read = iphone(casa, await new_code(ana)), 0

    async def zeros(most: int):
        nonlocal read
        read = 0
        yield form(b"PK\x03\x04" + bytes(3000))["content"][:-20]
        while read < most:
            read += 1 << 20
            yield bytes(1 << 20)

    headers = form(PIX)["headers"]
    for most, whole in ((40 << 20, True), (200 << 20, False)):
        answer = await phone.post("/atalho", content=zeros(most), headers=headers)
        assert answer.status_code == 415 and (read == most) is whole and read < 70 << 20


async def test_thirty_files_a_day_by_the_clock_of_the_casa(casa, ana):
    casa.llm.respond = lambda messages: asyncio.sleep(0, say("-"))
    casa.now = casa.now.replace(day=2, hour=2, minute=0)  # 23:00 of the first of December
    code = await new_code(ana)
    phone = iphone(casa, code)
    tried = [share(phone, receipt(width=600 + n)) for n in range(3)]
    assert (await share(phone, b"%PDF- nada")).status_code == 422  # does not count
    for n in range(28):
        assert (await share(phone, text=f"compra {n}")).status_code == 200
    first = (await shown(ana))[0]["id"]
    await casa.engine.idle()
    assert (await ana.post("/api/conversa/delete", json={"place": first})).status_code == 200  # counts still
    answers = await asyncio.gather(*tried)  # at the same moment
    assert sorted(answer.status_code for answer in answers) == [200, 200, 429]
    refused = await share(phone, text="mais uma")
    assert (refused.status_code, refused.text) == (429, "Você já enviou 30 arquivos pelo atalho hoje, o máximo por dia. Envie este pelo app do nheww.")
    assert len(await messages(casa)) == 30
    # The last one again, which the iPhone may send by itself, is there already.
    assert (await share(phone, text="compra 27")).text == ALREADY
    assert (await send(ana, PIX, key="app")).status_code == 201

    casa.pass_time(hours=1)
    assert (await share(phone, text="outra")).text == "Recebido"


# --- the code -------------------------------------------------------------------------------------

WORTHLESS = "Este atalho não vale mais. No nheww, abra Sua conta e crie outro código em Atalho do iPhone."


async def test_the_code_opens_nothing_else(casa, ana):
    code = await new_code(ana)
    stranger, phone = casa.phone(SHORTCUTS), iphone(casa, code)
    addresses = {(method, route.path.replace("{number:int}", "1")) for route in casa.app.routes for method in route.methods}
    assert len(addresses) > 50
    for method, path in sorted(addresses - {("POST", "/atalho")}):
        casa.pass_time(minutes=1)
        with_code = await phone.request(method, path, headers={"origin": "https://nheww.test"})
        without = await stranger.request(method, path)
        assert (with_code.status_code, with_code.content) == (without.status_code, without.content), path
    for cookie in ("__Host-nheww", "nheww-dev"):
        assert (await casa.phone(cookie=f"{cookie}={code}").get("/api/me")).status_code == 401


async def test_a_device_that_is_logged_in_sends_nothing_by_that_address_without_a_code(casa, ana):
    assert (await share(ana)).status_code == 401 and await messages(casa) == []


async def test_a_code_that_is_worth_nothing_is_refused_before_the_file_is_read(casa, ana):
    replaced = await new_code(ana)
    cancelled = await new_code(ana)
    assert (await ana.delete("/api/atalho")).status_code == 204
    read = 0

    async def body():
        nonlocal read
        read += 1
        yield b"x" * 1000

    for code in (replaced, cancelled, f"Bearer {replaced}", "inventado", "", None):
        answer = await iphone(casa, code).post("/atalho", content=body(), headers=form(PIX)["headers"])
        assert (answer.status_code, answer.text) == (401, WORTHLESS)
        answer = await iphone(casa, code).post("/atalho", content=body(), headers=form(PIX)["headers"] | {"content-length": "25000000"})
        assert (answer.status_code, answer.text) == (401, WORTHLESS)
        assert answer.headers["content-type"] == "text/plain; charset=utf-8"
        assert "www-authenticate" not in answer.headers  # the iPhone could ask for a password
    assert read == 0


async def test_the_code_can_be_typed_with_bearer_or_a_space_around_it(casa, ana):
    casa.llm.respond = lambda messages: asyncio.sleep(0, say("ok"))
    code = await new_code(ana)
    for n, typed in enumerate((code, f"Bearer {code}", f"bearer  {code}")):
        assert (await share(iphone(casa, typed), text=str(n))).text == "Recebido"


async def test_a_code_and_a_login_from_before_nheww_began_again_are_worth_nothing(casa, ana, tmp_path):
    """The same iPhone, and the same address: only the database is another one (#73)."""
    phone = iphone(casa, await new_code(ana))
    assert (await share(phone)).text == "Recebido"
    await casa.engine.idle()
    casa.path = tmp_path / "again" / "nheww.db"
    casa.path.parent.mkdir()
    await casa.restart()
    await casa.identity.set_login("Ana", PASSWORD)
    answer = await share(phone)
    assert (answer.status_code, answer.text) == (401, WORTHLESS)
    assert (await ana.get("/api/me")).status_code == 401 and await messages(casa) == []


async def test_a_code_that_is_cancelled_while_the_file_comes_in_sends_nothing(casa, ana):
    phone, sent = iphone(casa, await new_code(ana)), form(PIX)

    async def body():
        yield sent["content"][:300]
        await new_code(ana)
        yield sent["content"][300:]

    answer = await phone.post("/atalho", content=body(), headers=sent["headers"])
    assert (answer.status_code, answer.text) == (401, WORTHLESS) and await messages(casa) == []


async def test_each_person_has_one_and_sees_and_cancels_only_their_own(casa, ana):
    bruno = await with_bruno(casa)
    casa.llm.respond = lambda messages: asyncio.sleep(0, say("ok"))
    assert (await ana.get("/api/atalho")).json() == {"atalho": None}
    hers, his = await new_code(ana), await new_code(bruno)
    assert (await ana.get("/api/atalho")).json() == {"atalho": {"made_at": "2026-12-01T15:00:00Z", "last_used_at": None}}
    casa.pass_time(minutes=5)
    assert (await share(iphone(casa, hers))).text == "Recebido"
    computer = await casa.logged_in("Ana")
    for phone in (ana, computer):
        assert (await phone.get("/api/atalho")).json()["atalho"]["last_used_at"] == "2026-12-01T15:05:00Z"
        assert len((await phone.get("/api/devices")).json()["devices"]) == 2  # it is none of them
    assert (await bruno.get("/api/atalho")).json()["atalho"]["last_used_at"] is None

    assert (await bruno.delete("/api/atalho")).status_code == 204
    assert (await bruno.delete("/api/atalho")).status_code == 204  # on another device, at the same time
    assert (await share(iphone(casa, his), text="2")).status_code == 401
    assert (await share(iphone(casa, hers), text="2")).text == "Recebido"


async def test_it_lasts_until_the_password_is_reset_on_the_server(casa, ana):
    casa.llm.respond = lambda messages: asyncio.sleep(0, say("ok"))
    code = await new_code(ana)
    other = await casa.logged_in("Ana")
    assert (await other.put("/api/password", json={"current": PASSWORD, "new": "margarida branca"})).status_code == 204
    for device in (await ana.get("/api/devices")).json()["devices"]:
        await other.delete(f"/api/devices/{device['id']}")
    casa.pass_time(days=400)
    await casa.restart()
    assert (await share(iphone(casa, code))).text == "Recebido"

    reset = await casa.identity.set_login("Ana", PASSWORD)
    assert reset.atalho_cancelled
    assert (await share(iphone(casa, code), text="2")).status_code == 401
    again = await casa.logged_in("Ana")
    assert (await again.get("/api/atalho")).json() == {"atalho": None}
    assert not (await casa.identity.set_login("Ana", PASSWORD)).atalho_cancelled


async def test_only_a_hash_of_the_code_is_kept_and_no_log_has_it(casa, ana, caplog, monkeypatch):
    caplog.set_level("DEBUG")
    code = await new_code(ana)
    casa.llm.queue(say("ok"))
    await share(iphone(casa, code))
    monkeypatch.setattr(casa.files, "receive", None)
    broken = await share(iphone(casa, code), text="2")
    assert (broken.status_code, broken.text) == (500, "Deu um problema no nheww. Compartilhe de novo daqui a pouco.")
    await casa.engine.idle()
    assert caplog.records and code not in caplog.text and rows_with(casa.db, code) == []


# --- many of them ---------------------------------------------------------------------------------


async def test_wrong_codes_are_requests_of_strangers_and_an_atalho_is_not(casa, ana):
    casa.llm.respond = lambda messages: asyncio.sleep(0, say("ok"))
    good = iphone(casa, await new_code(ana), address="198.51.100.7")
    wrong = iphone(casa, "inventado", address="198.51.100.7")
    answers = [await wrong.post("/atalho", content=b"") for _ in range(301)]
    assert [answer.status_code for answer in answers] == [401] * 300 + [429]
    assert answers[-1].text == "O nheww está muito ocupado agora. Compartilhe de novo daqui a pouco."
    assert (await share(good)).text == "Recebido"


async def test_one_atalho_has_so_many_requests_at_a_time(casa, ana):
    casa.llm.respond = lambda messages: asyncio.sleep(0, say("ok"))
    phone, go_on, sent = iphone(casa, await new_code(ana)), asyncio.Event(), form(PIX)

    async def slow(inside: asyncio.Event):
        yield sent["content"][:300]
        inside.set()  # nheww asked for more of it
        await go_on.wait()
        yield sent["content"][300:]

    events = [asyncio.Event() for _ in range(4)]
    waiting = [asyncio.create_task(phone.post("/atalho", content=slow(inside), headers=sent["headers"])) for inside in events]
    await asyncio.wait_for(asyncio.gather(*(inside.wait() for inside in events)), 10)
    refused = await share(phone, text="2")
    assert (refused.status_code, refused.text) == (429, "Ainda estou recebendo outros arquivos seus. Compartilhe este de novo daqui a pouco.")
    go_on.set()
    assert {answer.status_code for answer in await asyncio.gather(*waiting)} == {200}
    assert (await share(phone, text="3")).text == "Recebido"


def test_the_proxy_lets_the_iphone_through_and_answers_it_in_words():
    """What it does with them was tried with a real Caddy (docs/DESIGN.md)."""
    root = Path(__file__).parent.parent
    if not (root / "Caddyfile").exists():
        pytest.skip("needs the repository")
    proxy, compose = (root / "Caddyfile").read_text(), (root / "compose.prod.yaml").read_text()
    way = proxy[proxy.index("handle @atalho {") : proxy.index("@stranger not header")]
    assert "reverse_proxy tcp4/atalhos:8000" in way and "buffers" not in way  # the code is seen before the file
    assert "max_size 64MB" in way and f'respond @atalho "{TOO_LARGE}"' in proxy
    assert proxy.index("handle @atalho {") < proxy.index("handle @stranger {")
    assert "aliases: [strangers, atalhos]" in compose
