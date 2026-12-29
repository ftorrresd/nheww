"""Searching the conversa (#54), over HTTP as a phone does it: what is found, as how many results, and
what a result shows."""

from __future__ import annotations

import time

import pytest

from nheww import exclusion
from nheww.conversa import StoredConversa
from nheww.models import Attachment, Inbound
from nheww.places import Place
from nheww.search import Search
from tests.helpers import FakeLLM, excluded, rows_with, say, use
from tests.over_http import ana, bruno  # noqa: F401 - fixtures
from tests.phones import PASSWORD, Casa, write
from tests.test_entries import corrected, lunch, midnight, opened

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

ASKED: set[str] = set()  # the words of these tests
QUIET = '{"kind": "talk"}'
LUNCH = {"kind": "expense", "amount": 45, "description": "Almoço", "counterparty": "Sabor Mineiro", "category": "Restaurantes", "method": "pix"}


@pytest.fixture
async def casa(tmp_path):
    casa = Casa(tmp_path / "nheww.db")
    casa.llm = FakeLLM()
    await casa.start()
    for name in ("Ana", "Bruno"):
        await casa.identity.set_login(name, PASSWORD)
    yield casa
    # What was kept up to date while things changed finds what nheww would after a new start.
    kept = casa.app.state.search
    for words in ASKED:
        assert await kept.find(words) == await Search(casa.store).find(words), words
    await casa.stop()


async def said(casa, phone, text: str, *turns) -> int:
    """A message, worked on to the end: nheww answers with `turns`, or stays out of it. -> its place."""
    casa.llm.queue(*turns) if turns else casa.llm.route(QUIET)
    key = f"{await casa.store.conversa_end()}"
    place = (await write(phone, text, key)).json()["id"]
    await casa.engine.idle()
    return place


async def asked(phone, words: str, **more):
    ASKED.add(str(words))
    return await phone.post("/api/conversa/search", json={"words": words} | more)


async def found(phone, words: str, **more) -> dict:
    answer = await asked(phone, words, **more)
    assert answer.status_code == 200, answer.text
    return answer.json()


async def results(phone, words: str) -> list[dict]:
    seen = await found(phone, words)
    assert seen["count"] == len(seen["results"])
    return seen["results"]


async def places(phone, words: str) -> list[int]:
    return [one["place"] for one in await results(phone, words)]


def marked(spans: list[dict]) -> str:
    """The words of a result, with what matched between brackets."""
    return "".join(f"[{one['text']}]" if one["match"] else one["text"] for one in spans)


async def sent_file(casa, name: str | None, read: str, text: str = "", kind: str = "document", lines=()) -> int:
    """Ana sends a file, and nheww reads it. -> the place of its message."""
    file = f"file-{await casa.store.conversa_end()}"
    message = await casa.store.receive(Inbound(1, key=f"key-{file}", text=text, attachments=(Attachment(kind, file, name=name, format="pdf" if kind == "document" else None),)))
    [kept] = await casa.store.attachments(message.message_id)
    read_from = {"pages": 1, "beyond": [], "blank": [], "stopped": None, "lines": [(Place(page=1), line) for line in lines]} if kind == "document" else None
    await casa.store.keep_readings([(kept["id"], read, read_from)])
    return message.message_id


# --- words ----------------------------------------------------------------------------------------


async def test_a_message_is_found_with_who_wrote_it_when_and_where_the_words_are(casa, ana, bruno):
    place = await said(casa, ana, "Passei na Padaria do Zé")
    await said(casa, bruno, "Que bom")
    [one] = await results(bruno, "padária")
    assert (one["place"], one["kind"], one["author"]["name"], one["at"]) == (place, "message", "Ana", "2026-12-01T15:00:00Z")
    assert marked(one["text"]) == "Passei na [Padaria] do Zé"


@pytest.mark.parametrize(
    ("words", "is_there"),
    [("pad", True), ("PÃO", True), ("adaria", False), ("zé padaria", True), ("padaria uva", False), ("pao", True), ("a\u0303", False),
     ("50%", True), ("%", True), ("_", False), ('"doce"', True), ("<b>", True), ("doce", True), ("' OR 1=1 --", False), ("\\", False), ("(", False), (".*", False), ("😀", True), ("*", False)],
)  # fmt: skip
async def test_words_are_found_by_how_they_begin_and_signs_are_only_signs(casa, ana, words, is_there):
    place = await said(casa, ana, 'Padaria do Zé: pa\u0303o com 50% de desconto, "doce" <b> 😀')
    assert await places(ana, words) == ([place] if is_there else [])


@pytest.mark.parametrize("words", ["", "   ", "\n"])
async def test_without_words_there_is_nothing(casa, ana, words):
    await said(casa, ana, "oi")
    assert await found(ana, words) == {"results": [], "count": 0, "before": None, "words": []}


async def test_the_words_around_the_match_are_shown_and_not_all_of_a_long_message(casa, ana):
    await said(casa, ana, "começo " * 60 + "a chave ficou com a vizinha " + "fim " * 60)
    [one] = await results(ana, "chave vizinha")
    text = marked(one["text"])
    assert "a [chave] ficou com a [vizinha] fim" in text
    assert text.startswith("…começo") and text.endswith("fim…") and len(text) < 180


async def test_what_nheww_wrote_is_found_as_it_is_read(casa, ana):
    await said(casa, ana, "@nheww quanto deu?", say("Deu **R$ 86,00** em <b>pão</b> &amp; leite"))
    [one] = await results(ana, "leite")
    assert (one["author"], marked(one["text"])) == (None, "Deu R$ 86,00 em pão & [leite]")
    assert await places(ana, "amp") == [] and await places(ana, "<b>") == []


# --- one result for one thing ---------------------------------------------------------------------


async def test_a_message_and_the_lancamento_it_became_are_one_result(casa, ana):
    place = await said(casa, ana, "almoço com a Carla no Sabor, 45", use(("record_transaction", LUNCH)), say("-"))
    [one] = await results(ana, "almoco")
    assert (one["place"], one["kind"], marked(one["title"]), marked(one["amount"])) == (place + 1, "entry", "Sabor Mineiro", "R$ 45,00")
    assert (marked(one["text"]), one["author"]["name"], one["state"]) == ("[Almoço], Restaurantes", "Ana", None)
    # What only the message says is the message, and what they say between them is the lançamento.
    assert await places(ana, "carla") == [place]
    [both] = await results(ana, "carla restaurantes")
    assert both["place"] == place + 1 and marked(both["text"]) == "almoço com a [Carla] no Sabor, 45"
    assert marked((await results(ana, "45"))[0]["amount"]) == "R$ [45],00"


async def test_a_message_that_became_two_lancamentos_is_found_as_the_one_that_matches(casa, ana):
    fuel = LUNCH | {"amount": 200, "description": "Gasolina", "counterparty": "Posto Avenida", "category": "Transporte"}
    place = await said(casa, ana, "almoço 45 e gasolina 200", use(("record_transaction", LUNCH), ("record_transaction", fuel)), say("-"))
    assert await places(ana, "gasolina") == [place + 2]
    assert await places(ana, "almoço") == [place + 1]
    assert await places(ana, "almoço gasolina") == [place]


async def test_a_lancamento_shown_twice_is_found_once_as_it_is_now(casa, ana):
    number = await lunch(casa)
    await StoredConversa(casa.store).show_entry(number, "atualizado", person=1)
    assert await places(ana, "mineiro") == [1]
    entry = (await opened(ana, number))["entry"]
    assert (await corrected(ana, entry, counterparty="Café Aurora", amount="1.234,50", description="Jantar", category="Lazer")).status_code == 200
    assert await places(ana, "mineiro") == [] == await places(ana, "restaurantes")
    for words in ("aurora", "jantar lazer", "1234,50", "1.234,50", "R$ 1.234", "r$1234", "1234.50"):
        assert await places(ana, words) == [1], words
    [category] = [one for one in casa.store.categories() if one["name"] == "Lazer"]
    casa.store.change_category(category["id"], "Passeios", None)
    assert await places(ana, "lazer") == [] and await places(ana, "passeios") == [1]


@pytest.mark.parametrize(("words", "is_there"), [("86", True), ("86,00", True), ("R$ 86,00", True), ("86,", True), ("00", False), ("6,00", False), (",00", True), ("87", False), ("86,50", False)])
async def test_an_amount_is_found_as_people_type_it(casa, ana, words, is_there):
    await lunch(casa, amount=86)
    assert await places(ana, words) == ([1] if is_there else [])


async def test_a_purchase_in_parcelas_is_one_result_with_its_total(casa, ana):
    await said(casa, ana, "geladeira 3000 em 10x", use(("record_transaction", LUNCH | {"amount": 3000, "description": "Geladeira", "counterparty": "Loja Andorinha", "method": "credit_card", "installments": 10})), say("-"))
    [one] = await results(ana, "andorinha")
    assert marked(one["amount"]) == "R$ 3.000,00"
    [each] = await results(ana, "300,00")
    assert each["place"] == one["place"] and marked(each["text"]) == "em 10x de R$ [300,00]"


async def test_a_file_is_one_result_with_the_line_that_matched(casa, ana):
    lines = ["Fatura de novembro", "10/11 PADARIA ESTRELA 12,00", "12/11 PADARIA ESTRELA PÃES 31,00"]
    place = await sent_file(casa, "fatura.pdf", "\n".join(lines), text="a do cartão", lines=lines)
    [one] = await results(ana, "padaria paes")
    assert (one["place"], one["file_kind"], marked(one["title"])) == (place, "document", "fatura.pdf")
    assert marked(one["text"]) == "12/11 [PADARIA] ESTRELA [PÃES] 31,00"
    [named] = await results(ana, "fatura")
    assert marked(named["title"]) == "[fatura].pdf" and marked(named["text"]) == "[Fatura] de novembro"
    assert await places(ana, "cartão estrela") == [place]  # its caption is with it
    assert (await results(ana, "cartao"))[0]["kind"] == "message"


async def test_a_receipt_and_its_lancamento_are_one_and_the_names_of_what_was_read_are_not_searched(casa, ana):
    casa.llm.reading = "TYPE: Pix receipt\nTOTAL AMOUNT: R$ 45,00\nPAID TO: Sabor Mineiro, Rua das Flores\nMERCHANT: not shown\nLEGIBILITY: good"
    place = await sent_file(casa, None, casa.llm.reading, kind="image")
    [photo] = await results(ana, "mineiro")
    assert (photo["kind"], photo["file_kind"], marked(photo["text"])) == ("file", "image", "Sabor [Mineiro], Rua das Flores")
    assert await places(ana, "paid") == await places(ana, "shown") == await places(ana, "receipt") == await places(ana, "good") == []
    [kept] = await casa.store.attachments(place)
    await lunch(casa, attachment_id=kept["id"])
    assert await places(ana, "mineiro") == [place + 1]
    assert await places(ana, "flores") == [place]


async def test_what_waits_for_a_detail_is_found_and_says_so(casa, ana):
    asks = use(("ask_question", {"question": "Qual foi o valor?", "options": ["45", "54"], "entry": {"kind": "expense", "counterparty": "Sabor Mineiro", "description": "Almoço"}}))
    place = await said(casa, ana, "almoço no Sabor", asks)
    [one] = await results(ana, "sabor")
    assert (one["place"], one["kind"], one["state"], marked(one["title"])) == (place + 1, "entry", "pending", "[Sabor] Mineiro")
    [question] = await results(ana, "qual valor")
    assert marked(question["text"]) == "[Qual] foi o [valor]?"
    assert (await ana.post("/api/conversa/discard", json={"place": place + 1})).status_code == 200
    assert (await results(ana, "sabor"))[0]["state"] == "discarded" and await places(ana, "valor") == []


# --- what is gone, or was never shown --------------------------------------------------------------


async def test_a_deleted_message_is_not_found_by_its_text_nor_by_its_files(casa, ana):
    place = await sent_file(casa, "contrato.pdf", "Aluguel da casa", text="olha o papel")
    await lunch(casa, attachment_id=1)  # which keeps the file
    for words in ("papel", "contrato", "aluguel"):
        assert await places(ana, words) == [place]
    assert (await ana.post("/api/conversa/delete", json={"place": place})).status_code == 200
    for words in ("papel", "contrato", "aluguel", "apagada"):
        assert await places(ana, words) == []


async def test_an_excluded_lancamento_is_found_while_it_is_shown_and_then_nothing_of_it_is(casa, ana):
    lines = ["Conta do mês", "SABOR MINEIRO 45,00", "OUTRA LOJA 10,00"]
    place = await sent_file(casa, "fatura.pdf", "\n".join(lines), lines=lines)
    number = await lunch(casa, attachment_id=1, document_lines=[2])
    await lunch(casa, attachment_id=1, document_lines=[3], counterparty="Outra Loja", shown=False)
    await excluded(casa.store, number)
    [one] = await results(ana, "mineiro")
    assert (one["place"], one["state"]) == (place + 1, "excluded")
    exclusion.erase_final(casa.store, midnight("2027-02-01"))
    assert await places(ana, "mineiro") == []
    assert await places(ana, "outra") == [place]


async def test_what_the_conversa_does_not_show_is_not_found(casa, ana):
    asks = use(("ask_question", {"question": "Foi no Pix?", "options": ["Sim, claro", "Dinheiro"]}))
    place = await said(casa, ana, "gastei no almoço", asks)
    question = (await ana.get("/api/conversa")).json()["items"][-1]
    assert await places(ana, "claro") == await places(ana, "dinheiro") == [place + 1]
    casa.llm.queue(say("-"))
    await ana.post("/api/conversa/answer", json={"question": question["question"]["id"], "option": 0})
    await casa.engine.idle()
    # The tap is an item of the thread that nobody sees: its answer is on the question.
    assert await places(ana, "claro") == [place + 1] and await places(ana, "dinheiro") == []
    await casa.store.add_message(kind="text", text=None)
    await casa.store.add_message(kind="text", text="")
    shown = {item["id"] for item in (await ana.get("/api/conversa")).json()["items"]}
    assert set(await places(ana, "-")) <= shown


async def test_the_words_of_an_audio_are_found_once_it_was_heard(casa, ana):
    message = await casa.store.receive(Inbound(1, key="audio-key", text="", attachments=(Attachment("voice", "file", duration=3),)))
    assert await places(ana, "uber") == []
    await casa.store.heard(message.message_id, "heard", "gastei trinta de uber")
    [one] = await results(ana, "uber")
    assert (one["kind"], marked(one["text"])) == ("message", "gastei trinta de [uber]")


async def test_what_was_there_before_nheww_started_is_found(casa, ana):
    place = await said(casa, ana, "A chave ficou na vizinha")
    await casa.restart()
    assert await places(ana, "vizinha") == [place]


async def test_a_previsto_is_found_and_then_its_lancamento_in_the_same_place(casa, ana):
    rent = {"kind": "expense", "name": "Aluguel", "counterparty": "Imobiliária Sol", "category": "Casa", "day": 1, "amount": "2.400,00", "varies": False, "month": "2026-12"}
    assert (await ana.post("/api/fixos", json=rent)).status_code == 200
    await casa.tick()
    [one] = await results(ana, "imobiliaria")
    assert (one["kind"], one["author"], marked(one["text"])) == ("message", None, "Aluguel, R$ 2.400,00, previsto para 01/12 · [Imobiliária] Sol · Casa")
    assert await places(ana, "2400") == [one["place"]]
    assert (await ana.post("/api/previstos/confirm", json={"fixo": 1, "month": "2026-12", "seen": "2.400,00", "amount": "2.410,00"})).status_code == 204
    [same] = await results(ana, "sol")
    assert (same["place"], same["kind"], marked(same["amount"])) == (one["place"], "entry", "R$ 2.410,00")
    assert await places(ana, "2400") == []


async def test_two_files_of_a_message_are_two_results_and_never_in_two_rounds(casa, ana):
    for n in range(20):
        files = tuple(Attachment("document", f"file-{n}-{one}", name=f"conta {one}.pdf", format="pdf") for one in range(3))
        await casa.store.receive(Inbound(1, key=f"key-files-{n}", text="as contas", attachments=files))
    first = await found(ana, "conta")
    assert (len(first["results"]), first["count"]) == (30, 60)
    again = await found(ana, "conta", before=first["before"])
    every = [(one["place"], one["file"]) for one in first["results"] + again["results"]]
    assert len(set(every)) == 60 and again["before"] is None
    await casa.store.add_message(kind="text", text="outra coisa")
    assert (await found(ana, "coisa conta"))["count"] == 0


# --- the list --------------------------------------------------------------------------------------


async def test_results_come_newest_first_a_round_at_a_time(casa, ana):
    for n in range(70):
        await casa.store.add_message(kind="text", text=f"recado {n}")
    seen, before, rounds = [], None, 0
    while rounds == 0 or before:
        page = await found(ana, "recado", before=before)
        assert page["count"] == 70 + (rounds > 0)
        if rounds == 0:  # what is said meanwhile moves nothing
            await casa.store.add_message(kind="text", text="recado novo")
        seen += [one["place"] for one in page["results"]]
        before, rounds = page["before"], rounds + 1
    assert seen == list(range(70, 0, -1)) and rounds == 3


async def test_two_years_of_the_conversa_are_searched_at_once(casa, ana):
    await lunch(casa)
    casa.db.run(
        "WITH RECURSIVE n(i) AS (SELECT 2 UNION ALL SELECT i + 1 FROM n WHERE i < 15000)"
        " INSERT INTO messages (id, changed, turn, direction, user_id, kind, text)"
        " SELECT i, i, i, 'in', 1, 'text', 'Fui à padaria, número ' || i || ', e comprei pão' FROM n"
    )
    await found(ana, "x")  # nheww reads them all as it starts
    begun = time.process_time()
    assert (await found(ana, "padaria pao"))["count"] == 14999
    assert (await found(ana, "14999"))["count"] == 1
    assert (await found(ana, "mineiro"))["count"] == 1
    assert time.process_time() - begun < 0.6  # three searches: some 50 ms on a computer at rest


@pytest.mark.parametrize("body", [{"words": "a" * 201}, {"words": "a", "before": 0}, {"words": "a", "before": "x"}, {"words": 3}, {}, {"words": "a", "person": 1}])
async def test_a_request_that_makes_no_sense_is_refused(casa, ana, body):
    answer = await ana.post("/api/conversa/search", json=body)
    assert answer.status_code == 422 and answer.json()["error"]


async def test_what_somebody_searches_for_is_kept_nowhere(casa, ana, bruno, caplog):
    caplog.set_level(0)
    await said(casa, ana, "oi")
    before = await casa.store.conversa_end()
    await found(ana, "segredo")
    await asked(ana, "segredo" * 100)
    await asked(ana, "segredo", before="x")
    assert "segredo" not in caplog.text and rows_with(casa.db, "segredo") == []
    assert await casa.store.conversa_end() == before and not casa.store.news.doing()
    assert (await ana.get("/api/conversa/search", params={"words": "x"})).status_code == 405
    assert (await casa.phone().post("/api/conversa/search", json={"words": "oi"})).status_code == 401
