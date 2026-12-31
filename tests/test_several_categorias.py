"""A lançamento has a list of categorias (#92). The migration that gave it one, 0002_several_categorias.sql, runs on an invented
ledger of the version before (tests/ledgers), and over HTTP everything is as that version showed it. And what the list is held to:
a gasto or an estorno has one at least, and its whole amount counts in each, and once in everything else."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

import sqlite3
from datetime import date

import pytest

from nheww.config import Settings
from nheww.copies import RecoveryKey, Sealer, records_name
from nheww.restore import InFolder, prepare, swap
from nheww.store import NeedsCategory
from tests import ledgers
from tests.helpers import FakeLLM, say, use
from tests.over_http import filed, with_people
from tests.phones import Casa, write
from tests.test_adding import sent
from tests.test_entries import corrected, opened
from tests.test_fixos import RENT, listed

SAVED = 23  # the gasto that a conferência made a transferência, and its categoria was merged into another afterwards


async def begun(path) -> Casa:
    casa = Casa(path)
    casa.llm = FakeLLM()
    casa.now = ledgers.NOW
    await casa.start()
    return casa


@pytest.fixture
async def old(tmp_path):
    """The program on what the version before left."""
    ledgers.load(1, tmp_path / "nheww.db")
    casa = await begun(tmp_path / "nheww.db")
    yield casa
    await casa.stop()


@pytest.fixture
async def casa(tmp_path):
    casa = Casa(tmp_path / "nheww.db")
    casa.llm = FakeLLM()
    yield await with_people(casa)
    await casa.stop()


@pytest.fixture
async def ana(casa):
    return await casa.logged_in("Ana")


def without_joint(where: str, seen: dict) -> dict:
    """An answer without what is said since #97 of the cotas that join others, which no cota of before did."""
    shown = (seen["cotas"] or {"each": [], "in_two": False}) if "/painel?" in where else None
    if shown:
        assert shown.pop("in_two") is False
    for one in shown["each"] if shown else seen["cotas"] if where == "/api/cotas" else ():
        assert one.pop("joins" if shown else "cotas") == []
    for one in seen["categories"] if where == "/api/categories" else ():
        assert not one["cota"] or one["cota"].pop("joined_by") == []
    return seen


async def same_as_before(casa: Casa) -> None:
    seen, before = await ledgers.everything(casa, await casa.logged_in("Ana")), ledgers.answers(1)
    assert seen.keys() == before.keys()
    # One word is another since then: the type of money that only changed place (#90).
    for entry in (what for where, what in before.items() if where.startswith("/api/entries/")):
        for change in (one for done in entry["history"] for one in done["changes"] if one["what"] == "Tipo"):
            for side in ("before", "after"):
                change[side] = "Transferência interna" if change[side] == "Transferência" else change[side]
    # And the names of the categorias have another name in what the model queries (#94).
    for query in (what for where, what in before.items() if where.startswith("query ")):
        query["columns"] = ["all_categories" if one == "category" else one for one in query["columns"]]
    for where, what in before.items():
        assert ledgers.known(without_joint(where, seen[where]), what) == what, where


# --- the upgrade ---------------------------------------------------------------------------------------------------


async def test_everything_that_people_see_is_as_it_was(old):
    assert old.db.value("PRAGMA user_version") >= 2
    await same_as_before(old)
    await old.restart()
    await same_as_before(old)


async def test_the_copy_of_before_the_upgrade_can_be_used_again(old, tmp_path):
    [copy] = (tmp_path / "backups").glob("*_version-1.db")
    kept = sqlite3.connect(copy)
    [(version,)] = kept.execute("PRAGMA user_version")
    assert version == 1 and "category_id" in [row[1] for row in kept.execute("PRAGMA table_info(transactions)")]
    kept.close()
    again = await begun(copy)
    await same_as_before(again)
    await again.stop()


async def test_a_copy_that_the_version_before_put_away_is_restored(tmp_path):
    key, now = RecoveryKey.new(), ledgers.NOW
    ledgers.load(1, tmp_path / "old.db")
    copies, name = tmp_path / "copies", records_name(now)
    copies.mkdir()
    Sealer(key.public).seal_records(tmp_path / "old.db", copies / name)
    settings = Settings(_env_file=None, database=tmp_path / "server" / "nheww.db", timezone="America/Sao_Paulo")
    await prepare(settings, InFolder(copies), key, name)
    await swap(settings, now)
    casa = await begun(settings.database)
    phone = await casa.logged_in("Ana")
    before = ledgers.answers(1)
    for address in ("/api/painel?period=2026-11", "/api/painel?period=2026", "/api/categories", "/api/entries/1", "/api/fixos", "/api/cotas"):
        seen = without_joint(address, ledgers.still((await phone.get(address)).json()))
        assert ledgers.known(seen, before[address]) == before[address], address
    await casa.stop()


async def test_a_conferencia_of_before_is_undone(old):
    ana = await old.logged_in()
    answer = await ana.post("/api/conferencias/1/undo")
    assert answer.status_code == 200, answer.text
    lunch, saved = [(await opened(ana, number))["entry"] for number in (22, SAVED)]
    assert (lunch["amount"], lunch["category"]) == ("44,00", "Alimentação")
    assert (saved["kind"], saved["amount"], saved["category"]) == ("expense", "250,00", "Lazer")
    assert (await ana.get("/api/entries/24")).status_code == 404  # it had recorded this one



async def test_what_waited_before_goes_on(old):
    """The answer to a question, and the buttons that make a fixo and change one."""
    ana = await old.logged_in()
    old.llm.queue(use(("record_transaction", {"kind": "expense", "amount": 90, "date": "2026-12-01", "description": "Jantar", "counterparty": "Sabor Mineiro", "method": "pix"})), say("-"))
    assert (await ana.post("/api/conversa/answer", json={"question": 1, "option": 0})).status_code == 200
    await old.engine.idle()
    [made] = [one["entry"] for one in (await ana.get("/api/conversa")).json()["items"] if one["entry"] and one["entry"]["amount"] == "90,00"]
    assert (made["category"], made["method"]) == ("Alimentação", "Pix")
    for place in (73, 76):
        assert (await ana.post("/api/fixos/offer", json={"place": place, "accepted": True})).status_code == 204
    assert {one["name"]: one["category"] for one in await listed(ana)} == {"Aluguel": "Outros", "Luz": "Contas", "Salário": None, "Academia": "Saúde", "Internet": "Contas"}


# --- one at least --------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", ["expense", "refund"])
async def test_a_gasto_or_an_estorno_without_a_categoria_is_refused_wherever_one_is_written(casa, ana, kind):
    nothing = {"error": "Escolha uma categoria.", "field": "categories"}
    refused = await sent(ana, kind=kind, category="")
    assert (refused.status_code, refused.json()) == (422, nothing)
    if kind == "expense":  # a fixo is never an estorno
        refused = await ana.post("/api/fixos", json=filed(RENT | {"category": ""}))
        assert (refused.status_code, refused.json()) == (422, nothing)
    # nheww: the tool sends it back, and the model asks.
    order = {"kind": kind, "amount": 45, "date": "2026-12-01", "description": "Almoço", "counterparty": "Sabor Mineiro", "method": "pix"}
    casa.llm.queue(use(("record_transaction", order)), say("De que foi?"))
    await write(ana, "45 no Sabor Mineiro", "a")
    await casa.engine.idle()
    assert casa.db.value("SELECT count(*) FROM transactions") == 0

    # A receita has none, and cannot become one of them without it.
    income = (await sent(ana, kind="income", category="")).json()["detail"]["entry"]
    refused = await corrected(ana, income, kind=kind, category="")
    assert (refused.status_code, refused.json()) == (422, nothing)
    assert (await corrected(ana, income, kind=kind, category="Casa")).status_code == 200
    number = income["number"]
    before = await opened(ana, number)
    assert (await corrected(ana, before["entry"], category="")).status_code == 422
    # And whatever else would write one: the ledger itself takes none.
    with pytest.raises(NeedsCategory):
        await casa.store.update_transaction(number, {"categories": []})
    with pytest.raises(NeedsCategory):
        await casa.store.insert_transaction(kind=kind, amount=45, currency="BRL", occurred_on=date(2026, 12, 1), hour=None, description="Almoço", counterparty="Loja Lua", method="pix", user_id=1)
    assert await opened(ana, number) == before and casa.db.value("SELECT count(*) FROM transactions") == 1


# --- several -------------------------------------------------------------------------------------------------------


async def test_the_whole_amount_counts_in_each_and_once_in_everything_else(casa, ana):
    """Nobody can give it two yet, but the ledger holds them."""
    trip = (await sent(ana, amount="300", category="Restaurantes", installments=3)).json()["detail"]["entry"]["number"]
    await sent(ana, amount="45", category="Mercado")
    changed = await casa.store.update_transaction(trip, {"categories": ["Transporte", "Restaurantes", "Transporte"]}, whole=True)
    assert changed["categories"] == ["Transporte", "Restaurantes"]  # in the order given, and none twice
    for names in (["Restaurantes"], ["Transporte", "Restaurantes"]):
        [found] = await casa.store.find_transactions(categories=names)
        assert found["categories"] == ["Transporte", "Restaurantes"]
    assert await casa.store.find_transactions(categories=["Transporte", "Mercado"]) == []

    ids = {one["name"]: one["id"] for one in (await ana.get("/api/categories")).json()["categories"]}
    await ana.post("/api/cotas", json={"limit": "900", "categories": [ids["Restaurantes"], ids["Transporte"]]})
    seen = (await ana.get("/api/painel?period=2026-12")).json()
    assert (seen["spending"], seen["entries"]) == ("145,00", 2)
    assert {one["name"]: one["amount"] for one in seen["categories"]} == {"Transporte": "100,00", "Restaurantes": "100,00", "Mercado": "45,00"}
    assert [one["amount"] for one in seen["people"]] == ["145,00"]
    behind = (await ana.get("/api/painel/entries?period=2026-12&of=cota:1")).json()
    assert (behind["amount"], behind["count"]) == ("100,00", 1)
    ledger = await casa.db.query_readonly("SELECT all_categories, amount FROM ledger WHERE occurred_on < '2027-01-01' ORDER BY amount")
    assert ledger["rows"] == [["Mercado", 45], ["Transporte, Restaurantes", 100]]

    # Merged, it has the one that stays once, in the first of their places.
    await casa.store.update_transaction(trip, {"categories": ["Transporte", "Casa", "Restaurantes"]}, whole=True)
    answer = await ana.post(f"/api/categories/{ids['Transporte']}/merge", json={"into": ids["Restaurantes"], "seen": 1})
    assert answer.status_code == 200, answer.text
    assert {tuple(one["categories"]) for one in await casa.store.parcelas(trip)} == {("Restaurantes", "Casa")}


async def in_three(phone) -> list[int]:
    """A purchase in 3x of Casa, whose second parcela is of Lazer too. -> its parcelas."""
    first = (await sent(phone, amount="300", category="Casa", installments=3)).json()["detail"]["entry"]["number"]
    numbers = [one["number"] for one in (await opened(phone, first, whole=True))["purchase"]]
    second = (await opened(phone, numbers[1]))["entry"]
    assert (await corrected(phone, second, categories=["Casa", "Lazer"])).status_code == 200
    return numbers


async def of_each(phone, numbers: list[int]) -> list[list[str]]:
    return [(await opened(phone, one))["entry"]["categories"] for one in numbers]


@pytest.mark.parametrize(
    ("now", "each"),
    [
        (["Casa", "Mercado"], [["Casa", "Mercado"], ["Casa", "Mercado", "Lazer"], ["Casa", "Mercado"]]),
        (["Mercado"], [["Mercado"], ["Mercado", "Lazer"], ["Mercado"]]),
        (["Lazer"], [["Lazer"]] * 3),
    ],
)
async def test_a_correction_of_the_whole_purchase_leaves_a_parcela_what_it_has_alone(casa, ana, now, each):
    numbers = await in_three(ana)
    bruno = await casa.logged_in("Bruno")
    whole = (await opened(bruno, numbers[0], whole=True))["entry"]
    assert whole["categories"] == ["Casa"]
    assert (await corrected(bruno, whole, whole=True, categories=now, description="Do jeito novo")).status_code == 200
    assert await of_each(ana, numbers) == each


async def test_given_the_same_ones_again_all_have_those_and_the_history_says_what_went(casa, ana):
    numbers = await in_three(ana)
    whole = (await opened(ana, numbers[0], whole=True))["entry"]
    assert (await corrected(ana, whole, whole=True, categories=["Casa"])).status_code == 200
    assert await of_each(ana, numbers) == [["Casa"]] * 3
    [change] = (await opened(ana, numbers[0], whole=True))["history"][-1]["changes"]
    assert (change["what"], change["before"], change["after"]) == ("Categoria retirada", None, "Lazer")


async def test_what_is_taken_from_the_purchase_goes_from_each_parcela(casa, ana):
    numbers = await in_three(ana)
    whole = (await opened(ana, numbers[0], whole=True))["entry"]
    await corrected(ana, whole, whole=True, categories=["Casa", "Mercado"])
    whole = (await opened(ana, numbers[0], whole=True))["entry"]
    await corrected(ana, whole, whole=True, categories=["Mercado"])
    assert await of_each(ana, numbers) == [["Mercado"], ["Mercado", "Lazer"], ["Mercado"]]


async def test_in_the_conversa_too_whichever_parcela_the_model_names(casa, ana):
    numbers = await in_three(ana)
    casa.llm.queue(use(("update_transaction", {"transaction_id": numbers[1], "whole": True, "add_category": "Mercado"})), say("Certo."))
    await write(ana, "nheww, a compra toda é também de Mercado", "k9")
    await casa.engine.idle()
    assert casa.llm.tool_results()[-1]["ok"]
    assert await of_each(ana, numbers) == [["Casa", "Mercado"], ["Casa", "Mercado", "Lazer"], ["Casa", "Mercado"]]
