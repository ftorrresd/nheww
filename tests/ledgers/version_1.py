"""How version_1.sql and version_1.json were made: with the program and the tests of 37dc493, the last commit before the second
migration, in whose tests/ this folder was put for it. Today's program does not run this, and nothing imports it.

    python -m tests.ledgers.version_1

In it: parcelas, estornos, a transferência that keeps its categoria, an excluded lançamento, fixos that changed, ended and were
confirmed, cotas, a meta, pending lançamentos, an open offer of a fixo, corrections, a categoria that was renamed and one that
was merged, a conferência that recorded and corrected, and a gasto that has no categoria, from before each needed one."""

from __future__ import annotations

import asyncio
import json
import shutil
import tempfile
from datetime import UTC, datetime
from decimal import Decimal
from itertools import count
from pathlib import Path

from tests.helpers import FakeLLM, is_entry, is_new, say, use
from tests.ledgers import HERE, NOW, everything
from tests.over_http import with_people
from tests.phones import Casa, write
from tests.test_conferencias import conta, give, page

keys = count()


def good(answer):
    assert answer.status_code < 300, (answer.request.url, answer.text)
    return answer.json() if answer.content else None


async def make(casa: Casa) -> None:
    ana, bruno = await casa.logged_in("Ana"), await casa.logged_in("Bruno")

    async def go(day: str) -> None:
        casa.now = datetime.fromisoformat(f"{day}T15:00:00").replace(tzinfo=UTC)
        await casa.tick()
        await casa.engine.idle()

    async def add(phone, day: str, amount: str, party: str, category: str, method: str = "pix", kind: str = "expense", what: str = "Compra", **more) -> int:
        given = {"key": f"formulario-{next(keys):04d}", "kind": kind, "amount": amount, "date": day, "description": what, "counterparty": party,
                 "category": category, "method": method, "person": 1 if phone is ana else 2}
        return good(await phone.post("/api/entries", json=given | more))["detail"]["entry"]["number"]

    async def change(phone, number: int, **fields) -> None:
        revision = (await casa.store.marks([number]))[number]["revision"]
        good(await phone.patch(f"/api/entries/{number}", json={"revision": revision} | fields))

    async def told(phone, text: str, *turns) -> None:
        casa.llm.queue(*turns)
        good(await write(phone, text, f"{next(keys):04d}"))
        await casa.engine.idle()
        assert not casa.llm.script

    async def number(name: str) -> int:
        return next(one["id"] for one in good(await ana.get("/api/categories"))["categories"] if one["name"] == name)

    await go("2026-09-03")
    for name in ("Lazer", "Bares", "Viagem"):
        await casa.store.resolve_category(name)
    one = await conta(ana)
    card = good(await ana.post("/api/cartoes", json={"name": "Cartão da Ana", "conta": one, "closes": 28, "due": 5, "digits": [{"digits": "1234", "use": "holder", "person": 1}]}))["cartoes"][0]["id"]
    rent = {"kind": "expense", "name": "Aluguel", "counterparty": "Imobiliária Sol", "category": "Casa", "day": 5, "amount": "2.400,00", "varies": False, "month": "2026-09"}
    good(await ana.post("/api/fixos", json=rent))
    good(await ana.post("/api/fixos", json=rent | {"name": "Luz", "counterparty": "Energia do Vale", "category": "Contas", "day": 10, "amount": "210,00", "varies": True}))
    good(await ana.post("/api/fixos", json=rent | {"name": "Salário", "kind": "income", "counterparty": "Horizonte Azul", "category": "", "amount": "5.200,00"}))
    good(await ana.post("/api/fixos", json=rent | {"name": "Academia", "counterparty": "Academia Corpo Ativo", "category": "Saúde", "day": 12, "amount": "90,00"}))
    fixos = {one["name"]: one["id"] for one in good(await ana.get("/api/fixos"))["fixos"]}
    good(await ana.post("/api/cotas", json={"limit": "900", "categories": [await number("Restaurantes"), await number("Delivery"), await number("Bares")]}))
    good(await ana.post("/api/cotas", json={"limit": "3.000", "categories": [await number("Casa"), await number("Mercado")]}))
    trip = good(await ana.post("/api/metas", json={"name": "Viagem", "amount": "5.000,00", "until": "2027-07-31"}))["metas"][0]["id"]
    good(await ana.post(f"/api/metas/{trip}/savings", json={"key": "form-00001", "what": "in", "amount": "300", "date": "2026-09-03", "time": "12:00"}))

    lunch = await add(ana, "2026-09-02", "86,50", "Sabor Mineiro", "Restaurantes")
    await add(ana, "2026-09-03", "398,70", "Mercado Bom Cesto", "Mercado", "debit_card", conta=one)
    await go("2026-09-20")
    sofa = await add(ana, "2026-09-18", "1.200,00", "Loja Azul", "Casa", "credit_card", cartao=card, installments=5)
    course = await add(bruno, "2026-09-19", "300", "Escola Lua", "Educação", "boleto", installments=3)
    bar = await add(bruno, "2026-09-19", "64,90", "Bar da Lua", "Bares")
    for name, month, seen in (("Aluguel", "2026-09", "2.400,00"), ("Luz", "2026-09", "210,00"), ("Salário", "2026-09", "5.200,00")):
        good(await ana.post("/api/previstos/confirm", json={"fixo": fixos[name], "month": month, "seen": seen} | ({"amount": "198,40"} if name == "Luz" else {})))
    good(await ana.post("/api/previstos/dismiss", json={"fixo": fixos["Academia"], "month": "2026-09"}))

    await go("2026-10-10")
    await change(ana, lunch, amount="96,50", category="Lazer")
    await change(bruno, lunch, category="Restaurantes", description="Almoço de domingo")
    await add(ana, "2026-10-08", "150", "Loja Azul", "Casa", "credit_card", kind="refund", cartao=card, what="Sofá")
    away = await add(bruno, "2026-10-09", "500", "Cofrinho Lua Azul", "Outros")
    await change(bruno, away, kind="transfer")
    gone = await add(bruno, "2026-10-09", "75", "Loja Lua", "Lazer")
    good(await bruno.post(f"/api/entries/{gone}/exclude", json={"revision": (await casa.store.marks([gone]))[gone]["revision"]}))
    await change(ana, course, whole=True, category="Lazer")
    second = [row["id"] for row in casa.db.rows("SELECT id FROM transactions WHERE description = 'Compra' AND purchase_id IS NOT NULL ORDER BY id")][1]
    await change(ana, second, category="Transporte")
    good(await ana.patch(f"/api/fixos/{fixos['Aluguel']}", json={k: v for k, v in rent.items() if k not in ("kind", "month")} | {"amount": "2.600,00", "category": "Outros", "month": "2026-12"}))
    good(await ana.post("/api/previstos/confirm", json={"fixo": fixos["Aluguel"], "month": "2026-10", "seen": "2.400,00"}))
    # What nheww recorded, asked and offered. The model is a script.
    await told(ana, "almoço 45 no Sabor Mineiro no pix", use(("record_transaction", {"kind": "expense", "amount": 45, "date": "2026-10-10", "description": "Almoço", "counterparty": "Sabor Mineiro", "category": "Restaurantes", "method": "pix"})), say("-"))

    await go("2026-11-28")
    await add(ana, "2026-11-20", "350", "Loja Azul", "Viagem", "credit_card", cartao=card, what="Mala")
    delivery = await add(bruno, "2026-11-21", "58,30", "iFood", "Delivery")
    told_lunch = await add(ana, "2026-11-05", "44", "Sabor Mineiro", "Restaurantes", "debit_card", conta=one)
    saved = await add(ana, "2026-11-07", "250", "Cofrinho Lua Azul", "Bares")
    given = await give(casa, ana, ("05", "-45.00", "Compra no débito - SABOR MINEIRO", "a1"), ("06", "-32.90", "Compra no débito - FARMACIA BOA HORA", "a2"))
    casa.llm.settles = [lambda there: [is_entry(m, told_lunch) if "SABOR" in name else is_new(m, "Farmácia Boa Hora", "Saúde") for name, m in there.items()]]
    good(await ana.post(f"/api/conferencias/{given['conferencia']['id']}/begin"))
    await casa.engine.idle()
    seen = await page(ana, given)
    assert {one["came"] for one in seen["movimentos"]} == {"added", "corrected"}
    # What a conferência does with a gasto that turns out to be a transferência.
    await casa.store.update_transaction(saved, {"kind": "transfer", "category_id": None}, conferencia=given["conferencia"]["id"])
    good(await ana.patch(f"/api/categories/{await number('Restaurantes')}", json={"name": "Alimentação", "description": "Comer fora"}))
    good(await ana.post(f"/api/categories/{await number('Bares')}/merge", json={"into": await number("Lazer"), "seen": 1}))
    await change(ana, delivery, category="Alimentação")
    await change(ana, bar, method="cash")

    await go("2026-12-01")
    await add(ana, "2026-12-01", "210,40", "Mercado Bom Cesto", "Mercado")
    await add(bruno, "2026-12-01", "30", "Mercado Bom Cesto", "Mercado", kind="refund")
    await add(ana, "2026-12-01", "120", "Ronalda", "", kind="income", what="Bolo")
    await add(ana, "2026-12-28", "80", "Cinema Lua", "Lazer")
    await casa.store.insert_transaction(kind="expense", amount=Decimal("12"), currency="BRL", occurred_at=casa.now, description="Pão", counterparty="Padaria", method="cash", user_id=2, created_by=2)
    good(await ana.post(f"/api/fixos/{fixos['Academia']}/end", json={"month": "2027-02"}))
    await told(ana, "paguei 90 no restaurante", use(("ask_question", {"question": "Como você pagou?", "options": ["Pix"], "entry": {"kind": "expense", "amount": 90, "category": "Alimentação", "counterparty": "Sabor Mineiro"}})))
    await told(bruno, "paguei 150 pra Ronalda", use(("ask_question", {"question": "Foi com o quê?", "options": ["Pix"], "entry": {"kind": "expense", "amount": 150, "counterparty": "Ronalda"}})))
    await told(ana, "internet 119,90 todo dia 12", use(("offer_fixo", {"what": "create", "name": "Internet", "kind": "expense", "amount": 119.9, "counterparty": "Rede Clara", "category": "Contas", "day": 12})), say("-"))
    await told(bruno, "o aluguel vai pra 2.700 em março", use(("offer_fixo", {"what": "change", "fixo": fixos["Aluguel"], "amount": 2700, "from_month": "2027-03"})), say("-"))
    assert sofa and casa.db.value("SELECT count(*) FROM pending_entries WHERE status = 'open'") == 2
    assert casa.db.value("SELECT count(*) FROM fixo_offers") == 2


async def main() -> None:
    folder = Path(tempfile.mkdtemp())
    casa = Casa(folder / "nheww.db")
    casa.llm = FakeLLM()
    casa.now = datetime(2026, 9, 1, 15, 0, tzinfo=UTC)
    await with_people(casa)
    await make(casa)
    casa.now = NOW
    phone = await casa.logged_in("Ana")
    await casa.restart()
    seen = await everything(casa, phone)
    lines = [f"{json.dumps(where)}: {json.dumps(what, ensure_ascii=False, separators=(',', ':'))}" for where, what in seen.items()]
    (HERE / "version_1.sql").write_text("\n".join(one for one in casa.db.conn.iterdump() if "push_key\" VALUES" not in one) + "\n")
    (HERE / "version_1.json").write_text("{\n" + ",\n".join(lines) + "\n}\n")
    await casa.stop()
    shutil.rmtree(folder)


if __name__ == "__main__":
    asyncio.run(main())
