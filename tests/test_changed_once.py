"""What somebody asks for in the conversa is done once and has its line, wherever nheww stops, whatever the model asks for when it
starts again, and also when the message is deleted or the run fails (#89). With every kind of thing that nheww creates and changes."""

from __future__ import annotations

import asyncio
import re
import shutil
from collections.abc import Callable
from dataclasses import dataclass

import pytest

from nheww.db import Database
from nheww.engine import INTERRUPTED
from nheww.llm import OutOfCredits
from tests.helpers import say, use
from tests.over_http import ana, bruno, casa  # noqa: F401 - fixtures
from tests.phones import write
from tests.test_asked_contas import CARD, LUA
from tests.test_contas import card, made
from tests.test_cotas import created as a_cota
from tests.test_fixos import items, make, told
from tests.test_metas import create as a_meta
from tests.test_relatorios import created as a_relatorio

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

RENT = {"asked": True, "name": "Aluguel", "kind": "expense", "amount": 2400, "day": 5, "category": "Casa"}
LUNCH = {"kind": "expense", "amount": 45, "description": "Almoço", "counterparty": "Sabor Mineiro", "category": "Restaurantes", "method": "pix"}


async def nothing(phone) -> None:
    pass


async def a_card(phone) -> None:
    await card(phone, await made(phone), closes=3, due=10)


async def a_lunch(casa, phone) -> None:
    await told(casa, phone, "almoço no Sabor Mineiro, 45 no pix", use(("record_transaction", LUNCH)), say("-"))


@dataclass
class Asked:
    """What somebody asks for, and what the model makes of it, which depends on what is there by then: `now` is one figure of it."""

    text: str
    tool: str
    args: Callable[[int], dict]
    line: str  # how the only line of it begins
    now: str = "SELECT 0"
    before: Callable = nothing


def fixed(**args) -> Callable[[int], dict]:
    return lambda now: args


ASKED = {
    "a new categoria": Asked("cria a categoria Viagem", "save_category", fixed(name="Viagem"), "✅ Categoria Viagem criada"),
    "a categoria": Asked("muda Restaurantes para Comer fora", "save_category", fixed(category="Restaurantes", name="Comer fora"), "✅ Categoria Restaurantes renomeada"),
    "a new cota": Asked("no máximo 800 por mês com restaurantes", "save_cota", fixed(categories=["Restaurantes"], limit=800), "✅ Cota criada"),
    "a cota": Asked(
        "aumenta a cota de restaurantes em 100", "save_cota", lambda now: {"cota": "Restaurantes", "limit": now // 100 + 100}, "✅ Cota alterada: Restaurantes. Limite: antes R$ 800,00, agora R$ 900,00.",
        "SELECT limit_cents FROM cota_terms", lambda phone: a_cota(phone, "800", "Restaurantes"),
    ),
    "a new fixo": Asked("põe o aluguel de 2400 como fixo, todo dia 5", "save_fixo", fixed(**RENT), "✅ Fixo criado"),
    "a fixo": Asked(
        "o aluguel aumentou 100", "save_fixo", lambda now: {"fixo": 1, "amount": now // 100 + 100}, "✅ Fixo alterado: Aluguel. Valor: antes R$ 2.400,00, agora R$ 2.500,00.",
        "SELECT amount_cents FROM fixo_terms ORDER BY month DESC", make,
    ),
    "a new meta": Asked("quero juntar 5000 pra viagem", "save_meta", fixed(name="Viagem", amount=5000), "✅ Meta criada"),
    "a meta": Asked(
        "aumenta a meta da viagem em 100", "save_meta", lambda now: {"meta": "Viagem", "amount": now // 100 + 100}, "✅ Meta alterada: Viagem. Valor: antes R$ 5.000,00, agora R$ 5.100,00.",
        "SELECT amount_cents FROM metas", lambda phone: a_meta(phone, name="Viagem", amount="5000"),
    ),
    "a new conta": Asked("cadastra minha conta corrente do Banco Lua", "save_account", fixed(**LUA), "✅ Conta cadastrada"),
    "a conta": Asked("a conta do Banco Lua agora chama Reserva", "save_account", fixed(what="account", change="Banco Lua", name="Reserva"), "✅ Conta alterada", before=made),
    "a new cartão": Asked("cadastra o cartão do Banco Lua, fecha dia 3 e vence dia 10", "save_account", fixed(**CARD), "✅ Cartão cadastrado", before=made),
    "a cartão": Asked(
        "o cartão agora fecha um dia depois, dia 4 ou 5", "save_account", lambda now: {"what": "card", "change": "Lua Azul", "closes": now + 1}, "✅ Cartão alterado: Lua Azul. Fecha no dia: antes 3, agora 4.",
        "SELECT closes FROM cartao_terms ORDER BY month DESC", a_card,
    ),
    "a new relatório": Asked("toda semana me conta quanto foi de mercado", "save_relatorio", fixed(name="Mercado", text="Quanto foi de mercado", every="week"), "✅ Relatório criado"),
    "a relatório": Asked("pausa o relatório Mercado", "save_relatorio", fixed(relatorio="Mercado", paused=True), "✅ Relatório pausado", before=lambda phone: a_relatorio(phone, name="Mercado")),
    "a previsto": Asked("esse mês não teve aluguel", "dismiss_previsto", fixed(previsto="F1 2026-12"), "✅ ", before=make),
    "a memória": Asked("lembra que o mercado é no crédito", "remember", fixed(text="O mercado é no crédito"), "✅ Memória registrada"),
}  # fmt: skip


def model(casa, one: Asked):
    """Like the real one, it does not remember what it did before a stop, and works out what they want from what is there."""

    async def respond(messages):
        if messages[-1]["role"] == "tool":
            return say("-")
        return use((one.tool, one.args(casa.db.value(one.now))))

    return respond


# What the casa has, but for the tables that are about the work itself and change with every start.
WORK = ("changes_made", "inbox", "runs", "audit_log", "sqlite_sequence", "devices", "jobs", "messages", "threads", "push_key", "opens")


def kept(casa) -> list[str]:
    work = tuple(f'INSERT INTO "{name}"' for name in WORK)
    rows = [row for row in casa.db.conn.iterdump() if row.startswith("INSERT") and not row.startswith(work)]
    return [re.sub(r"'\d{4}-\d\d-\d\d \d\d:[\d:.]+'", "then", row) for row in rows]


async def seen(phone) -> list[tuple]:
    return [(one["text"], one["opens"], one["entry"] and one["entry"]["amount"]) for one in await items(phone)]


@pytest.fixture(params=ASKED)
async def one(request, casa, ana) -> Asked:
    await ASKED[request.param].before(ana)
    return ASKED[request.param]


async def test_it_is_done_once_wherever_nheww_stops(casa, ana, one, tmp_path, monkeypatch):
    class Killed(BaseException):
        pass

    # It is written, and nheww does not get to it.
    casa.llm.respond = model(casa, one)
    await casa.engine.stop(0)
    with monkeypatch.context() as patch:
        patch.setattr(casa.engine, "_attend", lambda *_: asyncio.sleep(0))
        await write(ana, f"nheww, {one.text}", "k1")
    await casa.db.close()
    waiting = tmp_path / "waiting.db"
    shutil.copy(casa.path, waiting)

    async def life(dies_at: int | None) -> tuple[bool, list, list]:
        """nheww ends at the nth statement, and is started again."""
        for old in tmp_path.glob("nheww.db*"):
            if old.is_file():
                old.unlink()
        shutil.copy(waiting, casa.path)
        await casa.start()
        left, real = [dies_at], (Database.rows, Database.run)

        def frail(original):
            def statement(self, sql, *args):
                if left[0] is not None:
                    left[0] -= 1
                    if left[0] < 0:
                        raise Killed
                return original(self, sql, *args)

            return statement

        with monkeypatch.context() as patch:
            patch.setattr(Database, "rows", frail(real[0]))
            patch.setattr(Database, "run", frail(real[1]))
            try:
                await casa.engine.start()
            except BaseException as exc:
                if not any(isinstance(e, Killed) for e in [exc, *getattr(exc, "exceptions", ())]):
                    raise
            await asyncio.gather(casa.engine.stop(0), return_exceptions=True)
        await casa.db.close()
        await casa.start()
        for phone in casa.phones:
            phone._transport.app = casa.app
        await casa.engine.start()
        await casa.engine.idle()
        assert await casa.store.queued_count() == 0 and casa.db.value("SELECT count(*) FROM changes_made") == 0
        came = left[0] is not None and left[0] < 0, kept(casa), await seen(ana)
        await casa.engine.stop(0)
        await casa.db.close()
        return came

    try:
        _, there, said = await life(None)
        assert [text for text, _, _ in said if text.startswith("✅")] == [said[-1][0]] and said[-1][0].startswith(one.line)
        at, died = 0, True
        while died:
            died, *came = await life(at)
            assert came[1] == said, f"stopped at statement {at}"
            assert came[0] == there, f"stopped at statement {at}"
            at += 1
        assert at > 20
    finally:
        await casa.start()  # for the fixture, which stops it


async def begun(casa, phone, one: Asked) -> int:
    """nheww has done it, and is waiting for the model to go on. -> the message."""
    there, n = asyncio.Event(), 0

    async def stops(messages):
        nonlocal n
        n += 1
        if n == 1:
            return use((one.tool, one.args(casa.db.value(one.now))))
        there.set()
        await asyncio.Event().wait()

    casa.llm.respond = stops
    place = (await write(phone, f"nheww, {one.text}", "k1")).json()["id"]
    await asyncio.wait_for(there.wait(), 5)
    return place


async def test_its_line_is_there_when_the_message_is_deleted_meanwhile(casa, ana, bruno, one):
    place = await begun(casa, ana, one)
    done = kept(casa)
    assert (await ana.post("/api/conversa/delete", json={"place": place})).status_code == 200
    await casa.engine.idle()
    text, _, _ = (await seen(bruno))[-1]
    assert text.startswith(one.line) and kept(casa) == done
    assert casa.db.value("SELECT count(*) FROM changes_made") == 0


async def test_also_when_nheww_stops_just_then(casa, ana, bruno, one, monkeypatch):
    place = await begun(casa, ana, one)
    monkeypatch.setattr(casa.engine, "_abandon", lambda _: asyncio.sleep(0))
    await ana.post("/api/conversa/delete", json={"place": place})
    await casa.restart()
    await casa.engine.start()
    lines = [text for text, _, _ in await seen(bruno) if text.startswith(one.line)]
    assert len(lines) == 1


@pytest.mark.parametrize("error", [RuntimeError("down"), OutOfCredits("no credits")])
async def test_and_when_the_run_fails(casa, ana, bruno, one, error):
    async def fails(messages):
        if messages[-1]["role"] == "tool":
            raise error
        return use((one.tool, one.args(casa.db.value(one.now))))

    casa.llm.respond = fails
    await write(ana, f"nheww, {one.text}", "k1")
    await casa.engine.idle()
    lines = [text for text, _, _ in await seen(bruno) if text.startswith(one.line)]
    assert len(lines) == 1


# --- what is left of a message after a stop --------------------------------------------------------------


async def again(casa, *turns) -> list[list[dict]]:
    """nheww starts again, and the model does this."""
    casa.llm.respond = None
    casa.llm.queue(*turns)
    asked = len(casa.llm.requests)
    await casa.restart()
    await casa.engine.start()
    await casa.engine.idle()
    assert not casa.llm.script
    return casa.llm.requests[asked:]


async def test_the_model_is_told_what_is_done_and_does_the_rest(casa, ana):
    await begun(casa, ana, Asked("cria as metas Viagem, de 5000, e Carro, de 9000", "save_meta", fixed(name="Viagem", amount=5000), ""))
    car = ("save_meta", {"name": "Carro", "amount": 9000})
    [first, *_] = await again(casa, use(car), use(car), say("-"))
    context = first[1]["content"]
    assert "Meta criada: Viagem" in context and "do not do it again" in context and INTERRUPTED not in context
    assert [text for text, _, _ in await seen(ana)][1:] == ["✅ Meta criada: Viagem, R$ 5.000,00.", "✅ Meta criada: Carro, R$ 9.000,00."]


async def test_the_same_by_another_name_is_sent_back(casa, ana):
    """The name of a relatório is nheww's to choose, and it may choose another."""
    await begun(casa, ana, ASKED["a new relatório"])
    other = {"name": "Compras", "text": "Quanto foi de mercado", "every": "week"}
    await again(casa, use(("save_relatorio", other)), say("-"))
    assert "by another name" in casa.llm.tool_results()[-1]["error"]
    assert casa.db.value("SELECT count(*) FROM relatorios") == 1


async def test_what_was_not_done_of_the_same_thing_still_is(casa, ana):
    await a_meta(ana, name="Viagem", amount="5000")
    await begun(casa, ana, Asked("aumenta a meta da viagem em 100 e chama ela de Férias", "save_meta", fixed(meta="Viagem", amount=5100), ""))
    both, rest = {"meta": "Viagem", "amount": 5200, "name": "Férias"}, {"meta": "Viagem", "name": "Férias"}
    await again(casa, use(("save_meta", both)), use(("save_meta", rest)), say("-"))
    [refused, done] = casa.llm.tool_results()[-2:]
    assert "Call again with only what" in refused["error"] and done["ok"]
    assert [tuple(row) for row in casa.db.rows("SELECT name, amount_cents FROM metas")] == [("Férias", 510000)]
    assert [text for text, _, _ in await seen(ana)][1:] == [
        "✅ Meta alterada: Viagem. Valor: antes R$ 5.000,00, agora R$ 5.100,00.", "✅ Meta alterada: Férias. Nome: antes Viagem, agora Férias."
    ]  # fmt: skip


async def test_a_lancamento_is_corrected_once(casa, ana):
    await a_lunch(casa, ana)
    more = Asked("o almoço foi 10 a mais", "update_transaction", lambda now: {"transaction_id": 1, "amount": now // 100 + 10}, "", "SELECT amount_cents FROM transactions")
    await begun(casa, ana, more)
    await again(casa, use(("update_transaction", {"transaction_id": 1, "amount": 65})), say("-"))
    assert [amount for _, _, amount in await seen(ana)][-1] == "55,00"
    assert casa.db.value("SELECT amount_cents FROM transactions") == 5500


async def test_the_categoria_that_a_lancamento_creates_has_its_line_too(casa, ana, monkeypatch):
    new = {"category": "Festa", "category_description": "Aniversários"}
    question = {"question": "Em que categoria fica?", "options": ["Lazer"], "new_category": "Festa", "entry": LUNCH | {"category": None}}
    await told(casa, ana, "45 no Sabor Mineiro no pix", use(("ask_question", question)))
    [line] = [one for one in await items(ana) if one["question"]]
    there = asyncio.Event()

    async def stops(messages):
        if messages[-1]["role"] != "tool":
            return use(("record_transaction", LUNCH | new))
        there.set()
        await asyncio.Event().wait()

    casa.llm.respond = stops
    place = (await ana.post("/api/conversa", json={"key": "the-answer", "text": "cria a categoria Festa", "reply_to": line["id"]})).json()["id"]
    await asyncio.wait_for(there.wait(), 5)
    await ana.post("/api/conversa/delete", json={"place": place})
    await casa.engine.idle()
    assert "✅ Categoria Festa criada" in [text for text, _, _ in await seen(ana)]
