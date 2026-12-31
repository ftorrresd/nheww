"""Ledgers of earlier versions of nheww, each with what that version showed of it: `version_1.sql` is the whole database, and
`version_1.json` every answer of `everything`. All in them is invented. Both were made by the program of that time and are never
made again (version_1.py says how), so they are what a new version has to open and to show in the same way."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from nheww.db import SERIES

HERE = Path(__file__).parent
NOW = datetime(2026, 12, 20, 15, 0, tzinfo=UTC)  # when the ledger was looked at
PERIODS = ("2026-09", "2026-10", "2026-11", "2026-12", "2027-01", "2027-02", "2026", "2027", "2026-10-15..2026-12-05")

TYPES_SINCE = {"Transferência": "Transferência interna"}  # #90


def load(version: int, path: Path) -> None:
    """The database as that version left it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.executescript((HERE / f"version_{version}.sql").read_text())
    conn.execute(f"PRAGMA application_id = {SERIES}")
    conn.execute(f"PRAGMA user_version = {version}")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.close()


def answers(version: int) -> dict[str, Any]:
    """What it showed, with the words for the types as they are now, and that no item of the conversa was a relatório: only
    those were changed since, on purpose."""

    def now_called(one: dict[str, Any]) -> dict[str, Any]:
        if "blocks" in one:
            return one | {"titled": False}  # #102
        if one.get("what") != "Tipo":
            return one
        return one | {side: TYPES_SINCE.get(one[side], one[side]) for side in ("before", "after")}

    return json.loads((HERE / f"version_{version}.json").read_text(), object_hook=now_called)


async def everything(casa, phone) -> dict[str, Any]:
    """What a person of the casa can see of the ledger, by address: the figures, what is behind each, the full list, the
    lançamentos with their histories, the fixos, cotas, metas and conferências, the conversa; and what the model can ask."""
    seen: dict[str, Any] = {}

    async def get(address: str) -> Any:
        answer = await phone.get(address)
        assert answer.status_code in ((200, 404) if "of=cota" in address else (200,)), (address, answer.text)
        seen[address] = still(answer.json())
        return answer.json()

    categories = (await get("/api/categories"))["categories"]
    cotas = await get("/api/cotas")
    for page in ("choices", "fixos", "metas", "cartoes", "contas", "notes"):
        await get(f"/api/{page}")
    for period in PERIODS:
        painel = await get(f"/api/painel?period={period}")
        shares = [one["of"] for name in ("categories", "people", "methods") for one in painel[name]]
        kept = [f"cota:{one['id']}" for one in cotas["cotas"]] + ["cota:none"]
        for of in ("income", "spending", "left", *shares, *kept):
            await get(f"/api/painel/entries?period={period}&of={of}")
    asked = [
        *({"category": str(one["id"])} for one in categories),
        {"category": "none"},
        *({"kind": kind} for kind in ("expense", "refund", "income", "transfer")),
        *({"person": person, "category": str(one["id"])} for person in ("1", "2", "none") for one in categories),
        *({"period": period, "words": words} for period in (*PERIODS, "", "coming") for words in ("", "sabor", "casa")),
    ]
    for one in asked:
        answer = await phone.post("/api/painel/search", json=one | {"size": 500})
        assert answer.status_code == 200, answer.text
        seen[f"search {json.dumps(one)}"] = still(answer.json())
    for number in [row["id"] for row in casa.db.rows("SELECT id FROM transactions ORDER BY id")]:
        await get(f"/api/entries/{number}")
        await get(f"/api/entries/{number}?whole=1")
    for number in [row["id"] for row in casa.db.rows("SELECT id FROM conferencias ORDER BY id")]:
        await get(f"/api/conferencias/{number}")
    await get("/api/conversa")
    # The name is the question as version 1 was asked it. By categoria it is asked through `filed` since (#94).
    for table, which in (("ledger", ""), ("ledger WHERE category = 'Alimentação'", " WHERE id IN (SELECT entry FROM filed WHERE category = 'Alimentação')")):
        seen[f"query {table}"] = await casa.db.query_readonly(f"SELECT * FROM ledger{which} ORDER BY id", limit=1000)
    return seen


def known(answer: Any, before: Any) -> Any:
    """Without the fields that the version before did not have: what it did have is all there, as it was."""
    if isinstance(answer, dict) and isinstance(before, dict):
        return {name: known(value, before[name]) for name, value in answer.items() if name in before}
    if isinstance(answer, list) and isinstance(before, list) and len(answer) == len(before):
        return [known(one, was) for one, was in zip(answer, before, strict=True)]
    return answer


def still(answer: Any) -> Any:
    """Without the number of the last change to the ledger, which every start of the program begins anew."""
    if isinstance(answer, dict):
        return {name: still(value) for name, value in answer.items() if name != "ledger"}
    return [still(one) for one in answer] if isinstance(answer, list) else answer
