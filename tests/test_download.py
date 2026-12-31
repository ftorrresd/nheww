"""Baixar, over HTTP (#100): the lançamentos of the full list as a file. The page is in test_browser_download.py."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

import asyncio
import csv
import io
import logging
import re
import time
from datetime import date, timedelta
from zipfile import ZipFile

import pytest

from nheww.sheets import xlsx_book
from tests.helpers import excluded
from tests.over_http import ana  # noqa: F401 - a fixture
from tests.test_full_list import found, totals
from tests.test_painel import a_month, casa, cents, entry, painel  # noqa: F401 - a fixture too

HEADING = [
    "Número", "Data", "Hora", "Tipo", "Valor", "Descrição", "Contraparte", "Categorias", "Pagamento", "Cartão", "Conta",
    "Conta de destino", "Pessoa", "Parcela", "Observações", "Registrado em", "Efeito no saldo",
]  # fmt: skip


async def asked(phone, **wanted):
    return await phone.post("/api/painel/download", json=wanted)


async def as_json(phone, **wanted) -> list[dict]:
    answer = await asked(phone, format="json", **wanted)
    assert answer.status_code == 200, answer.text
    return answer.json()


async def as_csv(phone, **wanted) -> list[dict]:
    answer = await asked(phone, format="csv", **wanted)
    assert answer.status_code == 200, answer.text
    heading, *rows = csv.reader(io.StringIO(answer.content.decode("utf-8-sig"), newline=""), delimiter=";")
    assert heading == HEADING
    return [dict(zip(HEADING, row, strict=True)) for row in rows]


async def as_xlsx(phone, **wanted) -> bytes:
    answer = await asked(phone, **wanted)
    assert answer.status_code == 200, answer.text
    return answer.content


def written(file: bytes) -> list[dict]:
    """What the program reads in a spreadsheet that somebody sends it (sheets.py), which shares nothing with what writes one."""
    [sheet] = xlsx_book(file).sheets
    assert sheet.name == "Lançamentos"
    heading, *rows = [[cells[n].text if n in cells else "" for n in range(1, len(HEADING) + 1)] for _, cells in sheet.rows]
    assert heading == HEADING
    return [dict(zip(HEADING, row, strict=True)) for row in rows]


def reais(text: str) -> int:
    """ "-1234,5" in cents."""
    whole, _, rest = text.partition(",")
    return int(whole.replace(".", "") + f"{rest:0<2}")


async def test_a_file_has_what_the_ledger_says_of_each_lancamento(casa, ana):
    number = await entry(casa, "1234.5", "2026-12-01T17:30:00+00:00", shop="Sabor Mineiro", category="Restaurantes", person=2)
    trip = (await casa.store.resolve_category("Viagem"))[0]
    meals = casa.store.find_category("Restaurantes")["id"]
    await casa.store.update_transaction(number, {"description": "Jantar; com \"vista\"", "notes": "duas linhas\naqui", "category_ids": [meals, trip]})
    [row] = await as_csv(ana)
    assert row == {
        "Número": str(number), "Data": "01/12/2026", "Hora": "14:30", "Tipo": "Gasto", "Valor": "1234,50",
        "Descrição": "Jantar; com \"vista\"", "Contraparte": "Sabor Mineiro", "Categorias": "Restaurantes, Viagem", "Pagamento": "Pix",
        "Cartão": "", "Conta": "", "Conta de destino": "", "Pessoa": "Bruno", "Parcela": "", "Observações": "duas linhas\naqui",
        "Registrado em": "01/12/2026 12:00", "Efeito no saldo": "-1234,50",
    }  # fmt: skip


async def test_a_spreadsheet_has_numbers_days_and_hours_and_the_json_the_cents(casa, ana):
    number = await entry(casa, "1234.5", "2026-12-01T17:30:00+00:00")
    file = await as_xlsx(ana)
    with ZipFile(io.BytesIO(file)) as parts:
        sheet = parts.read("xl/worksheets/sheet1.xml").decode()
    # Days since 30/12/1899, and the hour as a part of one.
    assert '<c r="B2" s="2"><v>46357</v></c>' in sheet and '<c r="E2" s="4"><v>1234.50</v></c>' in sheet
    assert '<c r="Q2" s="4"><v>-1234.50</v></c>' in sheet
    [row] = written(file)
    assert (row["Número"], row["Data"], row["Hora"], row["Tipo"]) == (str(number), "01/12/2026", "14:30", "Gasto")
    assert row["Registrado em"].startswith("01/12/2026 12:00")
    [entry_] = await as_json(ana)
    assert entry_ == {
        "numero": number, "data": "2026-12-01", "hora": "14:30", "tipo": "Gasto", "valor_em_centavos": 123450, "valor": "1234.50",
        "descricao": "Mercado Bom Cesto", "contraparte": "Mercado Bom Cesto", "categorias": ["Mercado"], "pagamento": "Pix",
        "cartao": None, "conta": None, "conta_de_destino": None, "pessoa": "Ana", "parcela": None, "observacoes": None,
        "registrado_em": "2026-12-01T12:00:00", "efeito_no_saldo_em_centavos": -123450, "efeito_no_saldo": "-1234.50",
    }  # fmt: skip


BAD = ["=1+1", "+1", "-1", "@SUM(A1)", "\t=1", "\n=1", "\r=1", "  =1", "\uff1d1"]


async def test_a_text_that_begins_like_a_formula_is_only_a_text(casa, ana):
    for text in BAD:
        number = await entry(casa, "10", shop="Mercado")
        # As it is in the ledger, whatever the ways into it do to a text.
        casa.db.run("UPDATE transactions SET description = ?2, notes = ?2 WHERE id = ?1", number, text)
    casa.db.run("UPDATE categories SET name = '=Mercado' WHERE name = 'Mercado'")
    casa.db.run("UPDATE counterparties SET name = '@Mercado'")
    rows = await as_csv(ana)
    assert [row["Descrição"] for row in rows] == [row["Observações"] for row in rows] == [f"'{text}" for text in BAD]
    assert {(row["Categorias"], row["Contraparte"], row["Efeito no saldo"]) for row in rows} == {("'=Mercado", "'@Mercado", "-10,00")}
    file = await as_xlsx(ana)
    with ZipFile(io.BytesIO(file)) as parts:
        sheet, texts = (parts.read(f"xl/{name}.xml").decode() for name in ("worksheets/sheet1", "sharedStrings"))
    assert "<f" not in sheet and set(re.findall(r'<c r="F(?!1")\d+" s="(\d)" t="(\w+)"', sheet)) == {("6", "s")}
    assert '<t xml:space="preserve">=1+1</t>' in texts
    assert [row["descricao"] for row in await as_json(ana)] == BAD


async def test_no_text_breaks_the_file(casa, ana):
    number = await entry(casa, "10")
    text = 'a\x00b\x0b <&> "x" _x0041_ \U0001f389 \ufffe'
    casa.db.run("UPDATE transactions SET description = ?2 WHERE id = ?1", number, text)
    [row] = written(await as_xlsx(ana))
    assert row["Descrição"].replace("_x005F_", "_") == 'ab <&> "x" _x0041_ \U0001f389'
    assert len(await as_csv(ana)) == len(await as_json(ana)) == 1


async def test_each_kind_says_what_it_did_to_the_balance_and_the_sum_is_what_is_left(casa, ana):
    await a_month(casa)
    await entry(casa, "30.05", kind="refund", shop="Sabor Mineiro", category="Restaurantes")
    trip = (await casa.store.resolve_category("Viagem"))[0]
    dinner = await entry(casa, "100", category="Restaurantes")
    await casa.store.update_transaction(dinner, {"category_ids": [casa.store.find_category("Restaurantes")["id"], trip]})
    rows = await as_csv(ana, period="2026-12")
    assert not [row for row in rows if row["Valor"].startswith("-")]
    signs = {(row["Tipo"], "-" if row["Efeito no saldo"].startswith("-") else "0" if row["Efeito no saldo"] == "0,00" else "+") for row in rows}
    assert signs == {("Receita", "+"), ("Gasto", "-"), ("Estorno", "+"), ("Transferência interna", "0")}
    shown = await painel(ana, "2026-12")
    left = 520000 - 76050 + 3005 - 10000
    assert cents(shown["left"]) == left
    assert sum(reais(row["Efeito no saldo"]) for row in written(await as_xlsx(ana, period="2026-12"))) == left
    assert sum(cents(row["Efeito no saldo"]) for row in rows) == left
    assert sum(row["efeito_no_saldo_em_centavos"] for row in await as_json(ana, period="2026-12")) == left


async def test_it_has_what_the_list_finds_with_the_same_filters_and_comes_to_the_same(casa, ana):
    await a_month(casa)
    await entry(casa, "20", "2026-11-30", shop="Sabor Mineiro", category="Restaurantes")
    await entry(casa, "7", category=None, shop="Sem nada")
    await entry(casa, "500", "2027-01-05", kind="income", shop="Horizonte Azul", category="Salário")
    await entry(casa, "90", "2027-02-05", shop="Loja Azul", category="Casa")
    ids = {one["name"]: str(one["id"]) for one in await casa.store.list_categories()}
    tried = [
        {}, {"period": "2026-12"}, {"period": "2026"}, {"period": "week:2026-12-01"}, {"period": "2026-11-30..2026-12-01"}, {"period": "coming"},
        {"words": "sabor míneiro"}, {"words": "azul", "period": "2026-12"}, {"category": ids["Restaurantes"]}, {"category": "none"},
        {"person": "2"}, {"person": "none"}, {"method": "pix"}, {"kind": "transfer"}, {"kind": "expense", "person": "2", "words": "sabor"},
        {"words": "nada disso"},
    ]  # fmt: skip
    for wanted in tried:
        seen, rows = await found(ana, **wanted), await as_json(ana, **wanted)
        assert sorted(row["numero"] for row in rows) == sorted(line["number"] for line in seen["entries"]), wanted
        assert [row["data"] for row in rows] == sorted(row["data"] for row in rows)
        there = {name: cents(amount) for name, amount in totals(seen).items()}
        came = there.get("received", 0) + there.get("to_receive", 0) - there.get("spent", 0) - there.get("to_pay", 0)
        assert sum(row["efeito_no_saldo_em_centavos"] for row in rows) == came, wanted


async def test_with_two_categorias_it_has_what_is_in_both(casa, ana):
    await a_month(casa)
    trip, meals = (await casa.store.resolve_category("Viagem"))[0], casa.store.find_category("Restaurantes")["id"]
    dinner, bus = await entry(casa, "100", category="Restaurantes"), await entry(casa, "30", category="Viagem")
    await casa.store.update_transaction(dinner, {"category_ids": [meals, trip]})
    both = {"categories": [str(trip), str(meals)]}
    [row] = await as_json(ana, **both)
    assert (row["numero"], row["categorias"], row["efeito_no_saldo"]) == (dinner, ["Restaurantes", "Viagem"], "-100.00")
    assert totals(await found(ana, **both)) == {"spent": "100,00"}
    assert [one["numero"] for one in await as_json(ana, categories=[str(trip)])] == [dinner, bus]
    gone = await asked(ana, categories=[str(trip), "999"])
    assert (gone.status_code, gone.json()["error"]) == (404, "Uma destas categorias não existe mais. Escolha outra.")


async def test_however_many_are_on_the_screen_all_are_in_the_file(casa, ana):
    for n in range(5):
        await entry(casa, str(10 + n))
    assert len((await found(ana, size=2))["entries"]) == 2
    assert len(await as_json(ana, size=2)) == 5


async def test_what_is_excluded_or_waits_is_not_in_it_and_nothing_is_a_file_too(casa, ana):
    await excluded(casa.store, await entry(casa, "999"))
    assert await as_json(ana) == await as_csv(ana) == written(await as_xlsx(ana)) == []


async def test_a_parcela_is_a_row_and_says_which_it_is(casa, ana):
    casa_ = casa.store.find_category("Casa")["id"]
    await casa.store.insert_transaction(kind="expense", amount=1000, installments=3, currency="BRL", occurred_at=casa.now, description="Geladeira", category_ids=[casa_], counterparty="Loja Azul", method="credit_card", user_id=1, created_by=1)
    rows = await as_csv(ana)
    assert [(row["Parcela"], row["Data"][3:], row["Pagamento"]) for row in rows] == [
        ("1 de 3", "12/2026", "Crédito"), ("2 de 3", "01/2027", "Crédito"), ("3 de 3", "02/2027", "Crédito"),
    ]  # fmt: skip
    assert sum(cents(row["Efeito no saldo"]) for row in rows) == -100000


async def test_it_is_made_anew_of_what_the_ledger_has_when_it_is_asked_for(casa, ana):
    number = await entry(casa, "10")
    before = await as_json(ana)
    await casa.store.update_transaction(number, {"amount": 25})
    assert [row["valor"] for row in before + await as_json(ana)] == ["10.00", "25.00"]


@pytest.mark.parametrize(
    ("wanted", "name", "type"),
    [
        ({}, "lancamentos.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
        ({"period": "2026-12", "format": "csv", "words": "sabor"}, "lancamentos-2026-12.csv", "text/csv; charset=utf-8"),
        ({"period": "2026", "format": "json"}, "lancamentos-2026.json", "application/json"),
        ({"period": "week:2026-12-01"}, "lancamentos-2026-11-29-a-2026-12-05.xlsx", None),
        ({"period": "2026-12-01"}, "lancamentos-2026-12-01.xlsx", None),
        ({"period": "coming"}, "lancamentos-proximos-meses.xlsx", None),
    ],
)
async def test_it_is_a_file_to_save_with_a_name_and_no_browser_keeps_it(casa, ana, wanted, name, type):
    answer = await asked(ana, **wanted)
    assert answer.headers["content-disposition"] == f'attachment; filename="{name}"'
    assert answer.headers["cache-control"] == "no-store"
    assert type in (None, answer.headers["content-type"])


async def test_it_goes_compressed_to_whoever_can_open_it(casa, ana):
    await entry(casa, "10")
    for format in ("csv", "json"):
        packed = await asked(ana, format=format)
        plain = await ana.post("/api/painel/download", json={"format": format}, headers={"accept-encoding": "identity"})
        assert packed.headers["content-encoding"] == "gzip" and "content-encoding" not in plain.headers
        assert packed.content == plain.content
    assert "content-encoding" not in (await asked(ana)).headers


async def test_without_a_login_there_is_nothing(casa):
    await entry(casa, "10", shop="Sabor Mineiro")
    for format in ("xlsx", "csv", "json"):
        answer = await asked(casa.phone(), format=format)
        assert answer.status_code == 401 and "Sabor" not in answer.text and "content-disposition" not in answer.headers


@pytest.mark.parametrize(
    ("wanted", "status", "error"),
    [
        ({"category": "999"}, 404, "Esta categoria não existe mais. Escolha outra."),
        ({"person": "999"}, 404, "Esta pessoa não existe mais. Escolha outra."),
        ({"period": "2026-13"}, 422, "Não entendi o período."),
        ({"format": "xls"}, 422, None),
    ],
)
async def test_what_cannot_be_looked_for_is_refused_in_words(casa, ana, wanted, status, error):
    answer = await asked(ana, **wanted)
    assert answer.status_code == status and error in (None, answer.json()["error"])


async def test_one_that_could_not_be_made_says_so_and_no_log_has_the_words(casa, ana, caplog, monkeypatch):
    caplog.set_level(logging.DEBUG)
    monkeypatch.setattr("nheww.downloading.SECONDS", 0.0)
    answer = await asked(ana, words="segredo")
    assert (answer.status_code, answer.json()["error"]) == (503, "Não deu para fazer o arquivo agora. Tente de novo.")
    assert "a file to download was not made" in caplog.text and "segredo" not in caplog.text
    monkeypatch.undo()
    assert (await asked(ana, words="segredo")).status_code == 200


# --- ten years ------------------------------------------------------------------------------------------------------


def ten_years(casa, count: int = 37_000) -> None:
    """Invented lançamentos, some ten a day, put there at once. A third of them has two categorias."""
    db = casa.db
    first = date(2016, 12, 1)
    with db.transaction() as conn:
        conn.executemany("INSERT INTO counterparties (name, slug) VALUES (?, ?)", [(f"Loja {n}", f"loja {n}") for n in range(400)])
        shops = [row["id"] for row in db.rows("SELECT id FROM counterparties")]
        kinds = ("expense",) * 8 + ("income", "refund")
        rows = [
            (kinds[n % 10], 1000 + n % 9000, first + timedelta(days=n // 11), f"Compra número {n} do mês", shops[n % 400], 1 + n % 2, casa.now)
            for n in range(count)
        ]
        conn.executemany(
            "INSERT INTO transactions (kind, amount_cents, occurred_on, description, counterparty_id, user_id, recorded_at, method, search)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, 'pix', '')",
            rows,
        )
        conn.execute("INSERT INTO transaction_categories SELECT id, 1, 1 + id % 5 FROM transactions")
        conn.execute("INSERT INTO transaction_categories SELECT id, 2, 6 + id % 5 FROM transactions WHERE id % 3 = 0")


async def test_ten_years_do_not_hold_up_who_writes(casa, ana):
    ten_years(casa)
    slowest = 0.0
    for format in ("xlsx", "csv", "json"):
        file = asyncio.create_task(asked(ana, format=format))
        while not file.done():
            before = time.perf_counter()
            await asyncio.sleep(0.005)
            slowest = max(slowest, time.perf_counter() - before)
        answer = await file
        assert answer.status_code == 200
        if format == "json":
            assert len(answer.json()) == 37_000
    assert slowest < 0.5  # made in here, each would stop everybody for seconds
