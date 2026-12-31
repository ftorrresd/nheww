"""The Painel over HTTP: the figures of any period, the lançamentos behind each, and how a device
learns that they changed. nheww's answers come from the same calculation (the last part)."""

from __future__ import annotations

import json
import socket
import sqlite3
from datetime import UTC, datetime
from decimal import Decimal

import pytest

from nheww.tools import RunState, Toolbox
from nheww.web.server import listen
from tests.helpers import excluded
from tests.over_http import ana, with_people  # noqa: F401 - fixtures
from tests.phones import Casa, ServedCasa, live

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name


@pytest.fixture
async def casa(tmp_path):
    casa = await with_people(Casa(tmp_path / "nheww.db"))
    yield casa
    await casa.stop()


@pytest.fixture
async def served(tmp_path):
    casa = await with_people(ServedCasa(tmp_path / "nheww.db"))
    yield casa
    await casa.stop()


async def entry(casa: Casa, amount: str, when: str = "2026-12-01", *, kind: str = "expense", shop: str = "Mercado Bom Cesto", category: str | None = "Mercado", method: str = "pix", person: int = 1) -> int:
    """A lançamento of the ledger, however it got there. `when`: the casa's day, or a moment in UTC."""
    moment = datetime.fromisoformat(when)
    if moment.tzinfo is None:
        moment = moment.replace(hour=12, tzinfo=casa.db.tz)
    unfiled = category is None and kind in ("expense", "refund")
    filed = [(await casa.store.resolve_category(category or "Outros"))[0]] if category or unfiled else []
    saved = await casa.store.insert_transaction(
        kind=kind, amount=Decimal(amount), currency="BRL", occurred_at=moment, description=shop,
        counterparty=shop, method=method, user_id=person, category_ids=filed, created_by=person,
    )
    if unfiled:  # one from before each needed a categoria
        casa.db.run("DELETE FROM transaction_categories WHERE transaction_id = ?1", saved["id"])
    return saved["id"]


async def a_month(casa: Casa) -> None:
    """December: 5.200,00 in and 760,50 out. A transfer and an excluded one count nowhere."""
    await entry(casa, "5200", kind="income", shop="Horizonte Azul", category="Salário", method="ted")
    await entry(casa, "398.70")
    await entry(casa, "210.40", shop="Energia do Vale", category="Energia", method="boleto", person=2)
    await entry(casa, "86.50", shop="Sabor Mineiro", category="Restaurantes")
    await entry(casa, "64.90", shop="Sabor Mineiro", category="Restaurantes", method="unknown", person=2)
    await entry(casa, "1000", kind="transfer", shop="Cofrinho Lua Azul", category="Investimentos")
    await excluded(casa.store, await entry(casa, "999", category="Casa"))


async def painel(phone, period: str | None = None) -> dict:
    answer = await phone.get("/api/painel", params={"period": period} if period else {})
    assert answer.status_code == 200, answer.text
    return answer.json()


async def behind(phone, period: str, of: str, size: int = 100) -> dict:
    answer = await phone.get("/api/painel/entries", params={"period": period, "of": of, "size": size})
    assert answer.status_code == 200, answer.text
    return answer.json()


def cents(shown: str) -> int:
    return int(shown.replace(".", "").replace(",", ""))


def shares(parts: list[dict]) -> list[tuple]:
    return [(part["name"], part["amount"], part["entries"]) for part in parts]


def bounds(answer: dict) -> tuple[str, str, str]:
    return answer["period"]["kind"], answer["period"]["first"], answer["period"]["last"]


# --- the figures ----------------------------------------------------------------------------------


async def test_a_month_shows_what_came_in_what_went_out_and_what_is_left(casa, ana):
    await a_month(casa)
    await entry(casa, "50", "2026-11-30")
    seen = await painel(ana)
    assert bounds(seen) == ("month", "2026-12-01", "2026-12-31")
    assert (seen["income"], seen["spending"], seen["left"]) == ("5.200,00", "760,50", "4.439,50")
    assert seen["entries"] == 5
    assert shares(seen["categories"]) == [("Mercado", "398,70", 1), ("Energia", "210,40", 1), ("Restaurantes", "151,40", 2)]
    assert shares(seen["people"]) == [("Ana", "485,20", 2), ("Bruno", "275,30", 2)]
    assert shares(seen["methods"]) == [("Pix", "485,20", 2), ("Boleto", "210,40", 1), ("Não informado", "64,90", 1)]
    assert (await painel(ana, "2026-11"))["spending"] == "50,00"


async def test_spending_more_than_came_in_leaves_less_than_nothing(casa, ana):
    await entry(casa, "1500.05")
    await entry(casa, "1000", kind="income", category="Salário")
    assert (await painel(ana))["left"] == "-500,05"


async def test_the_parts_add_up_to_the_whole_to_the_cent(casa, ana):
    # 0,10 + 0,20 and thousands of the like are where a floating point number goes wrong.
    for n in range(300):
        await entry(casa, f"{n % 7}.{n % 97 + 1:02d}", category=("Mercado", "Casa", None)[n % 3], method=("pix", "cash")[n % 2], person=n % 2 + 1)
    whole = sum(Decimal(f"{n % 7}.{n % 97 + 1:02d}") for n in range(300))
    seen = await painel(ana)
    assert cents(seen["spending"]) == whole * 100
    for parts in (seen["categories"], seen["people"], seen["methods"]):
        assert sum(cents(part["amount"]) for part in parts) == whole * 100
        assert sum(part["entries"] for part in parts) == 300
    assert "Sem categoria" in [part["name"] for part in seen["categories"]]


async def test_a_month_begins_and_ends_in_the_time_zone_of_the_casa(casa, ana):
    casa.now = datetime(2026, 12, 1, 2, 30, tzinfo=UTC)  # still 30 November in São Paulo
    await entry(casa, "10", "2026-12-01T02:30:00+00:00")
    seen = await painel(ana)
    assert (seen["today"], bounds(seen)[1], seen["spending"]) == ("2026-11-30", "2026-11-01", "10,00")
    casa.pass_time(minutes=30)
    seen = await painel(ana)
    assert (seen["today"], bounds(seen)[1], seen["spending"]) == ("2026-12-01", "2026-12-01", "0,00")


# --- the periods ----------------------------------------------------------------------------------


async def test_a_week_a_year_or_two_dates_can_be_chosen(casa, ana):
    for day, amount in (("2025-12-31", "1"), ("2026-01-01", "2"), ("2026-03-07", "4"), ("2026-03-08", "8"), ("2026-03-14", "16"), ("2026-03-15", "32"), ("2026-12-31", "64")):
        await entry(casa, amount, day)
    # A week goes from Sunday to Saturday, whichever of its days is asked for.
    for day in ("2026-03-08", "2026-03-11", "2026-03-14"):
        week = await painel(ana, f"week:{day}")
        assert (*bounds(week), week["spending"]) == ("week", "2026-03-08", "2026-03-14", "24,00")
    year = await painel(ana, "2026")
    assert (*bounds(year), year["spending"]) == ("year", "2026-01-01", "2026-12-31", "126,00")
    dates = await painel(ana, "2026-03-07..2026-03-15")
    assert (*bounds(dates), dates["spending"]) == ("dates", "2026-03-07", "2026-03-15", "60,00")
    assert (await painel(ana, "2026-03-15"))["spending"] == "32,00"  # one day


async def test_the_period_says_what_is_around_it_so_that_no_device_works_with_dates(casa, ana):
    period = (await painel(ana, "2026-01"))["period"]
    assert (period["text"], period["earlier"], period["later"]) == ("2026-01", "2025-12", "2026-02")
    assert (period["month"], period["week"], period["year"]) == ("2026-01", "week:2025-12-28", "2026")
    week = (await painel(ana, "week:2026-12-29"))["period"]
    assert (week["earlier"], week["text"], week["later"]) == ("week:2026-12-20", "week:2026-12-27", "week:2027-01-03")
    # From a period that has today in it, one goes to the week or the month of today.
    year = (await painel(ana, "2026"))["period"]
    assert (year["month"], year["week"], year["earlier"], year["later"]) == ("2026-12", "week:2026-11-29", "2025", "2027")
    dates = (await painel(ana, "2026-03-07..2026-03-15"))["period"]
    assert (dates["earlier"], dates["later"], dates["month"]) == ("2026-02-26..2026-03-06", "2026-03-16..2026-03-24", "2026-03")


async def test_a_period_says_whether_it_is_over(casa, ana):
    states = {text: (await painel(ana, text))["period"]["state"] for text in ("2026-11", "2026-12", "2027-01", "2026-12-01", "2026-11-30")}
    assert states == {"2026-11": "over", "2026-12": "running", "2027-01": "coming", "2026-12-01": "running", "2026-11-30": "over"}


@pytest.mark.parametrize("period", ["2026-13", "2026-02-30", "26", "ontem", "2026-03-15..2026-03-07", "week:", "0001", "9999-12", "2026-3", "2026-03..2026-04", "٢٠٢٦"])
async def test_what_is_no_period_is_refused(ana, period):
    for address in ("/api/painel", "/api/painel/entries"):
        answer = await ana.get(address, params={"period": period, "of": "spending"})
        assert (answer.status_code, answer.json()) == (422, {"error": "Não entendi o período."})


# --- the months, as columns ------------------------------------------------------------------------


async def test_the_months_are_there_from_the_first_lancamento_to_now(casa, ana):
    months = (await painel(ana))["months"]
    assert (len(months), months[0]["month"], months[-1]["month"]) == (12, "2026-01", "2026-12")  # never fewer than a year
    await entry(casa, "100", "2025-06-10")
    await entry(casa, "50", "2026-12-01")
    await entry(casa, "0.01", "2026-10-01")
    months = {m["month"]: (m["spending"], m["size"]) for m in (await painel(ana, "2025"))["months"]}
    assert (len(months), list(months)[0], list(months)[-1]) == (19, "2025-06", "2026-12")
    assert (months["2025-06"], months["2026-12"], months["2025-07"]) == (("100,00", 1000), ("50,00", 500), ("0,00", 0))
    assert months["2026-10"] == ("0,01", 1)  # as small as it is, it is not nothing


async def test_the_columns_and_the_month_agree_after_every_change_whoever_makes_it(casa, ana):
    await entry(casa, "100")
    assert (await painel(ana))["this_month"]["spending"] == "100,00"
    await casa.store.update_transaction(1, {"amount": Decimal("70")})
    assert (await painel(ana))["this_month"]["spending"] == "70,00"
    with sqlite3.connect(casa.path) as prompt:  # `make prod-sql`
        prompt.execute("UPDATE transactions SET amount_cents = 5000")
    seen = await painel(ana)
    assert (seen["this_month"]["spending"], seen["months"][-1]["spending"], seen["spending"]) == ("50,00", "50,00", "50,00")
    casa.pass_time(days=31)
    assert (await painel(ana))["this_month"] == {"month": "2027-01", "spending": "0,00", "size": 0, "state": "running", "still": None, "still_size": 0, "total": "0,00", "estimate": False}


async def test_a_coming_month_is_there_only_when_something_is_recorded_for_it(casa, ana):
    await entry(casa, "70", "2027-02-03")
    months = (await painel(ana))["months"]
    assert [(m["month"], m["spending"], m["state"]) for m in months[-3:]] == [("2026-12", "0,00", "running"), ("2027-01", "0,00", "coming"), ("2027-02", "70,00", "coming")]


async def test_a_wrong_year_does_not_make_a_thousand_columns(casa, ana):
    await entry(casa, "70", "1926-12-01")
    await entry(casa, "70", "2126-12-01")
    months = (await painel(ana))["months"]
    assert (len(months), months[0]["month"], months[-1]["month"]) == (12, "2026-01", "2026-12")
    assert (await painel(ana, "1926"))["spending"] == "70,00"  # where it can still be found


# --- the lançamentos behind a figure ----------------------------------------------------------------


async def test_every_figure_opens_the_lancamentos_it_is_made_of(casa, ana):
    await a_month(casa)
    await entry(casa, "7", category=None)
    seen = await painel(ana)
    figures = {"income": seen["income"], "spending": seen["spending"], "left": seen["left"]}
    figures |= {part["of"]: part["amount"] for part in seen["categories"] + seen["people"] + seen["methods"]}
    assert len(figures) == 3 + 4 + 2 + 3
    for of, amount in figures.items():
        found = await behind(ana, "2026-12", of)
        assert found["amount"] == amount, of
        assert found["count"] == len(found["entries"])
        signs = {"income": 1, "expense": -1 if of == "left" else 1}
        assert sum(signs[one["kind"]] * cents(one["amount"]) for one in found["entries"]) == cents(amount), of
    [mercado] = (await behind(ana, "2026-12", seen["categories"][0]["of"]))["entries"]
    assert (mercado["counterparty"], mercado["amount"], mercado["category"], mercado["person"]) == ("Mercado Bom Cesto", "398,70", "Mercado", "Ana")


async def test_a_list_says_what_it_is_of_and_begins_with_the_latest(casa, ana):
    for day in (3, 1, 2):
        await entry(casa, str(day), f"2026-12-0{day}")
    [part] = (await painel(ana))["categories"]
    found = await behind(ana, "2026-12", part["of"], 2)
    assert (found["name"], found["period"]["text"], found["amount"], found["count"]) == ("Mercado", "2026-12", "6,00", 3)
    assert [one["date"] for one in found["entries"]] == ["2026-12-03", "2026-12-02"]
    assert (await behind(ana, "2026-12", "spending"))["name"] is None


async def test_a_figure_that_does_not_exist_is_refused(casa, ana):
    for of in ("", "all", "category:", "category:99", "person:9", "method:cheque", "category:1;", "person:-1"):
        answer = await ana.get("/api/painel/entries", params={"period": "2026-12", "of": of})
        assert (answer.status_code, answer.json()) == (404, {"error": "Isso não está mais no Painel."}), of
    assert (await ana.get("/api/painel/entries", params={"period": "2026-12", "of": "left", "size": "0"})).status_code == 422


# --- live ------------------------------------------------------------------------------------------


async def test_every_change_to_the_ledger_is_told_to_every_device(served):
    ana, bruno = await served.logged_in(), await served.logged_in("Bruno")
    store = served.store
    async with live(ana, 0) as hers, live(bruno, 0) as his:
        seen = [await anext(hers), await anext(his)]
        assert seen[0]["ledger"] == seen[1]["ledger"] == (await painel(ana))["ledger"]
        assert seen[0]["today"] == "2026-12-01"

        async def told(change) -> None:
            """Both are, and asking again gives the figures of that moment."""
            await change
            for n, feed in enumerate((hers, his)):
                news = await anext(feed)
                while news["ledger"] == seen[n]["ledger"]:
                    news = await anext(feed)
                assert news["ledger"] > seen[n]["ledger"]
                seen[n] = news
            assert (await painel(bruno))["ledger"] >= seen[1]["ledger"]

        await told(entry(served, "100"))  # which the conversa does not show: a line of a long PDF
        assert (await painel(bruno))["spending"] == "100,00"
        await told(store.update_transaction(1, {"amount": Decimal("54")}))
        assert (await painel(bruno))["spending"] == "54,00"
        await told(excluded(store, 1))
        assert (await painel(bruno))["spending"] == "0,00"
        await told(store.restore_transaction(1))
        await told(store.rename_category("Mercado", "Compras", None))
        assert (await painel(bruno))["categories"][0]["name"] == "Compras"


async def test_talk_does_not_say_that_the_ledger_changed(served):
    ana = await served.logged_in()
    async with live(ana, 0) as feed:
        before = await anext(feed)
        await served.store.add_message(kind="text", direction="in", user_id=1, text="oi")
        after = await anext(feed)
    assert after["items"] and after["ledger"] == before["ledger"]


async def test_the_ledger_is_newer_after_a_restart(served):
    phone = await served.logged_in()
    await entry(served, "1")
    before = (await painel(phone))["ledger"]
    await served.restart()
    assert served.db.ledger > before


async def test_a_device_without_a_login_sees_no_figure(casa):
    for address in ("/api/painel", "/api/painel/entries?of=left"):
        assert (await casa.phone().get(address)).status_code == 401


# --- nheww's answers ---------------------------------------------------------------------------------


async def ask(casa: Casa, **asked) -> dict:
    """What nheww is told when it asks for figures in answer to Ana."""
    people = await casa.store.people()
    run = RunState(await casa.store.create_thread(1), people[0], casa.now.astimezone(casa.db.tz))
    toolbox = Toolbox(casa.store, casa.engine.settings, run, people)
    return json.loads(await toolbox.call("get_figures", json.dumps(asked)))


async def query(casa: Casa, sql: str) -> list[list]:
    return (await casa.db.query_readonly(sql))["rows"]


def said(amount: str) -> str:
    """An amount of the Painel as the model reads it."""
    return amount.replace(".", "").replace(",", ".")


async def test_nheww_is_told_the_figures_the_painel_shows(casa, ana):
    await a_month(casa)
    await entry(casa, "0.10", "2026-11-05", category=None, method="cash")
    await entry(casa, "0.20", "2026-10-31", person=2)
    for period in ("2026-12", "2026-11", "2026", "week:2026-12-01", "2026-10-31..2026-12-01", "2026-09"):
        told, seen = await ask(casa, period=period), await painel(ana, period)
        assert [told[name] for name in ("income", "spending", "left")] == [said(seen[name]) for name in ("income", "spending", "left")]
        assert (told["first"], told["last"], told["entries"]) == (seen["period"]["first"], seen["period"]["last"], seen["entries"])
        for by, parts in (("category", "categories"), ("person", "people")):
            assert [amount for _, amount in told[f"spending_by_{by}"]] == [said(part["amount"]) for part in seen[parts]]
        assert [amount for _, amount in told["spending_by_method"]] == [said(part["amount"]) for part in seen["methods"]]
    told = await ask(casa, period="2026-12")
    assert told["spending_by_category"] == [["Mercado", "398.70"], ["Energia", "210.40"], ["Restaurantes", "151.40"]]
    assert told["spending_by_method"][-1] == ["unknown", "64.90"]


async def test_nheww_can_ask_for_one_category_person_or_method(casa, ana):
    await a_month(casa)
    assert (await ask(casa, period="2026-12", person="Bruno"))["spending"] == "275.30"
    assert (await ask(casa, period="2026-12", categories=["restaurantes"]))["spending"] == "151.40"
    both = await ask(casa, period="2026-12", categories=["Restaurantes"], person="Ana", method="pix")
    assert (both["spending"], both["entries"]) == ("86.50", 1)
    assert "left" not in both  # what is left is of the casa, or of a person
    unknown = await ask(casa, period="2026-12", categories=["Lazer"])
    assert unknown["ok"] is False and "Restaurantes" in unknown["error"]
    assert "period" in (await ask(casa, period="dezembro"))["error"]


async def test_nheww_is_told_that_a_month_is_not_over_and_how_each_month_was(casa, ana):
    await a_month(casa)
    await entry(casa, "50", "2026-10-02")
    running = await ask(casa, period="2026-12")
    assert running["state"] == "running" and "2026-12-01" in running["note"]
    assert "by_month" not in running
    over = await ask(casa, period="2026-11")
    assert over["state"] == "over" and "note" not in over
    since = await ask(casa, period="2026-10-01..2026-12-31")
    assert since["by_month"] == [
        {"month": "2026-10", "income": "0.00", "spending": "50.00", "left": "-50.00"},
        {"month": "2026-11", "income": "0.00", "spending": "0.00", "left": "0.00"},
        {"month": "2026-12", "income": "5200.00", "spending": "760.50", "left": "4439.50"},
    ]
    # Only of whole months: the rest of a month cut in two would be told as if it were in the period.
    assert "by_month" not in await ask(casa, period="2026-10-15..2026-12-01")


async def test_what_counts_as_spending_is_the_same_in_the_queries_nheww_writes(casa, ana):
    await a_month(casa)
    [[spent, received]] = await query(casa, "SELECT round(sum(spent), 2), round(sum(received), 2) FROM ledger WHERE occurred_on LIKE '2026-12%'")
    seen = await painel(ana)
    assert (f"{spent:.2f}", f"{received:.2f}") == (said(seen["spending"]), said(seen["income"]))


def test_the_end_of_an_answer_does_not_wait_for_its_beginning_to_be_acknowledged():
    """It cost every request some 40 ms, the Painel's among them."""
    with listen("127.0.0.1", 0) as listening, socket.create_connection(listening.getsockname()):
        connection, _ = listening.accept()
        with connection:
            assert connection.getsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY)
