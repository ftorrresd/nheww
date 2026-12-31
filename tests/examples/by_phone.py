"""An example that is played with the two phones of the casa, over HTTP and with real files: a conferência or a relatório, which are more
than messages and what came of each. It is a function that sends, taps and looks (`Phones`), and says what it expected (`Phones.expect`)."""

from __future__ import annotations

import re
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from zoneinfo import ZoneInfo

from nheww.llm import LLM
from nheww.relatorios import SUGGESTED
from nheww.text import normalize
from tests.phones import PASSWORD, Casa

PEOPLE = {"Ana": 1, "Bruno": 2}
SAO_PAULO = ZoneInfo("America/Sao_Paulo")


@dataclass(frozen=True)
class Played:
    name: str
    about: str
    play: Callable[[Phones], Awaitable[None]]
    now: str = "2026-12-04 12:00"
    known: str | None = None


class NotAsExpected(Exception):
    """What follows was written for another course of things."""


@dataclass
class Phones:
    casa: Casa
    people: dict[str, Any]  # the phone of each
    used: Callable[[], list[str]] = list  # the tools that the model called since it was last asked
    problems: list[str] = field(default_factory=list)
    steps: list[dict[str, Any]] = field(default_factory=list)  # as the runner keeps them
    _sent: int = 0

    @classmethod
    @asynccontextmanager
    async def of(cls, example: Played, llm: LLM, used: Callable[[], list[str]] = list) -> AsyncIterator[Phones]:
        with TemporaryDirectory(prefix="nheww-example-") as folder:
            casa = Casa(Path(folder) / "nheww.db")
            casa.now = datetime.fromisoformat(example.now).replace(tzinfo=SAO_PAULO).astimezone(UTC)
            casa.llm = llm
            await casa.start()
            try:
                for name in PEOPLE:
                    await casa.identity.set_login(name, PASSWORD)
                yield cls(casa, {name: await casa.logged_in(name) for name in PEOPLE}, used)
            finally:
                await casa.stop()

    # --- what the casa has before ---

    async def conta(self, name: str, bank: str, agency: str, number: str, whose: str, holder: str, kind: str = "checking") -> int:
        given = {"name": name, "bank": bank, "agency": agency, "number": number, "kind": kind, "owners": [PEOPLE[whose]], "holders": [holder]}
        return (await self._post("/api/contas", given))["contas"][-1]["id"]

    async def cartao(self, name: str, conta: int, closes: int, due: int, **digits: str) -> int:
        """`digits`: who uses the card that ends in what, the holder first: Bruno="1234"."""
        cards = [{"digits": its, "use": "additional" if n else "holder", "person": PEOPLE[who]} for n, (who, its) in enumerate(digits.items())]
        return (await self._post("/api/cartoes", {"name": name, "conta": conta, "closes": closes, "due": due, "digits": cards}))["cartoes"][-1]["id"]

    async def fixo(self, name: str, party: str, category: str, day: int, amount: str, first: str, kind: str = "expense") -> None:
        given = {"kind": kind, "name": name, "counterparty": party, "category": category, "day": day, "amount": amount, "varies": False, "month": first}
        now, self.casa.now = self.casa.now, datetime.fromisoformat(f"{first}-01T12:00").replace(tzinfo=SAO_PAULO).astimezone(UTC)
        await self._post("/api/fixos", given)  # that month began, and was not over
        self.casa.now = now

    async def told(self, who: str, day: str, amount: str, party: str, category: str | None, method: str, words: str = "Compra", kind: str = "expense") -> int:
        """Somebody told nheww of this before."""
        store = self.casa.store
        found = store.find_category(category) if category else None
        if category and found is None:
            raise ValueError(f"no such categoria: {category}")
        made = await store.insert_transaction(
            kind=kind, amount=amount, currency="BRL", occurred_on=date.fromisoformat(day), hour=None, description=words, counterparty=party,
            method=method, user_id=PEOPLE[who], created_by=PEOPLE[who], category_ids=[found["id"]] if found else [],
        )
        return made["id"]

    # --- what people do ---

    async def sends(self, who: str, data: bytes | str, name: str, text: str = "") -> dict[str, Any]:
        """A file, as the app sends it. -> the conferência, once nheww has read it."""
        await self._says(who, text, [await self._file(who, data, name)])
        self._step(who, f"{text} [{name}]".strip(), [_shown(await self.conferencia())])
        return await self.conferencia()

    async def asks(self, who: str, data: bytes | str, name: str, question: str) -> list[str]:
        """A question about a file. -> what nheww wrote."""
        last = max((one["changed"] for one in await self._items()), default=0)
        await self._says(who, question, [await self._file(who, data, name)])
        new = [one for one in await self._items() if one["changed"] > last and one["author"] is None]
        self._step(who, f"{question} [{name}]", [_item(one) for one in new])
        return [one["text"] for one in new]

    async def writes(self, who: str, text: str) -> list[dict[str, Any]]:
        """A message. -> what is new or changed in the conversa after it."""
        last = max((one["changed"] for one in await self._items()), default=0)
        await self._says(who, text, [])
        new = [one for one in await self._items() if one["changed"] > last and one["author"] is None]
        self._step(who, text, [_item(one) for one in new])
        return new

    async def begins(self, who: str = "Ana") -> dict[str, Any]:
        """"Pode conferir", and nheww is done with what it can do alone. -> its page."""
        number = (await self.conferencia())["id"]
        answer = await self.people[who].post(f"/api/conferencias/{number}/begin")
        if answer.status_code == 409:
            self.stop(f"it cannot begin: {answer.json()['error']}")
        self._good(answer)
        await self.casa.engine.idle()
        page = await self.page()
        self._step(who, "[Pode conferir]", [_shown(page["conferencia"]), *_all_of(page)])
        return page

    async def taps(self, who: str, question: dict[str, Any], label: str) -> None:
        code = next((one["code"] for one in [*question["answers"], *question["more"]] if one["label"] == label), None)
        if code is None:
            self.stop(f"{question['said']}: no button {label!r}")
        self._good(await self.people[who].post(f"/api/conferencias/doubts/{question['id']}/tap", json={"code": code}))
        await self.casa.engine.idle()
        self._step(who, f"[{label}] {question['said']}", [_shown(await self.conferencia())])

    async def excludes(self, who: str, absent: dict[str, Any]) -> None:
        """One that the extratos do not have, on the page."""
        entry, number = absent["entry"], (await self.conferencia())["id"]
        given = {"answer": "exclude", "entries": [entry["number"]], "revision": entry["revision"]}
        self._good(await self.people[who].post(f"/api/conferencias/{number}/absent", json=given))
        await self.casa.engine.idle()
        self._step(who, f"[Excluir] {entry['counterparty']}", [_shown(await self.conferencia())])

    async def undoes(self, who: str = "Ana") -> None:
        self._good(await self.people[who].post(f"/api/conferencias/{(await self.conferencia())['id']}/undo"))
        await self.casa.engine.idle()

    async def relatorio(self, name: str, text: str, every: str) -> None:
        """A new one, on the day and at the hour that the page suggests."""
        day, hour = SUGGESTED[every]
        await self._post("/api/relatorios", {"name": name, "text": text, "every": every, "day": day, "time": hour})
        self._step("Ana", f"[Novo relatório] {name}: {text}", [])

    async def pauses(self, name: str) -> None:
        there = (await self.people["Ana"].get("/api/relatorios")).json()["relatorios"]
        one = next(one for one in there if one["name"] == name)
        self._good(await self.people["Ana"].patch(f"/api/relatorios/{one['id']}", json={"revision": one["revision"], "paused": True}))

    async def comes(self, when: str) -> list[str]:
        """The clock of the casa gets there. -> what the relatórios that came say, without their names."""
        last = max((one["changed"] for one in await self._items()), default=0)
        self.casa.now = datetime.fromisoformat(when).replace(tzinfo=SAO_PAULO).astimezone(UTC)
        await self.casa.tick()
        await self.casa.engine.idle()
        new = [one["text"] for one in await self._items() if one["changed"] > last and one["titled"]]
        self._step("nheww", when, new)
        if not new:
            self.stop(f"no relatório came on {when}")
        return [re.sub(r"<[^>]+>", "", text).partition("\n")[2] for text in new]

    # --- what they see ---

    async def conferencia(self) -> dict[str, Any]:
        """The item of the last one in the conversa."""
        found = next((one["conferencia"] for one in reversed(await self._items()) if one["conferencia"]), None)
        if found is None:
            self.stop("no conferência was opened")
        return found

    async def page(self) -> dict[str, Any]:
        answer = await self.people["Ana"].get(f"/api/conferencias/{(await self.conferencia())['id']}")
        self._good(answer)
        return answer.json()

    async def painel(self, month: str) -> dict[str, str]:
        """What came in and what was spent in a month, and by categoria."""
        answer = await self.people["Ana"].get(f"/api/painel?period={month}")
        self._good(answer)
        seen = answer.json()
        return {"receitas": seen["income"], "gastos": seen["spending"]} | {one["name"]: one["amount"] for one in seen["categories"]}

    async def ledger(self) -> list[dict[str, Any]]:
        """Every lançamento there is, by day."""
        rows = self.casa.db.rows(
            "SELECT t.id, t.kind, t.amount_cents AS cents, CAST(t.occurred_on AS TEXT) AS day, p.name AS party, t.method,"
            " (SELECT group_concat(c.name, ', ' ORDER BY x.place) FROM transaction_categories x JOIN categories c ON c.id = x.category_id WHERE x.transaction_id = t.id) AS category,"
            " u.name AS person, t.description, t.conta_id, t.to_conta_id, t.cartao_id FROM transactions t JOIN counterparties p ON p.id = t.counterparty_id"
            " LEFT JOIN users u ON u.id = t.user_id"
            " WHERE t.status = 'confirmed' ORDER BY t.occurred_on, t.id"
        )
        return [dict(row) for row in rows]

    # --- what was expected ---

    def expect(self, what: str, got: Any, *wanted: Any) -> bool:
        """`wanted`: any of these."""
        if got in wanted:
            return True
        self.problems.append(f"{what}: expected {' or '.join(map(repr, wanted))}, got {got!r}")
        return False

    def expect_same(self, what: str, got: list[Any], wanted: list[Any]) -> bool:
        """The same things, in any order. What is missing and what is too much is told apart."""
        left = list(got)
        missing = [one for one in wanted if one not in left or left.remove(one)]  # type: ignore[func-returns-value]
        self.problems += [f"{what}: not there: {one!r}" for one in missing]
        self.problems += [f"{what}: not expected: {one!r}" for one in left]
        return not missing and not left

    def stop(self, why: str) -> Any:
        self.problems.append(why)
        raise NotAsExpected(why)

    def _step(self, who: str, said: str, happened: list[str]) -> None:
        self.steps.append({"from": who, "said": said, "expected": [], "happened": happened, "tools": self.used(), "reply": []})

    async def _file(self, who: str, data: bytes | str, name: str) -> dict[str, str]:
        data = data.encode() if isinstance(data, str) else data
        answer = await self.people[who].post("/api/files", content=data, headers={"content-type": "application/octet-stream"})
        self._good(answer)
        return {"file": answer.json()["file"], "name": name}

    async def _says(self, who: str, text: str, files: list[dict[str, str]]) -> None:
        self._sent += 1
        self.casa.pass_time(minutes=1)
        self._good(await self.people[who].post("/api/conversa", json={"key": f"message-{self._sent}", "text": text, "files": files}))
        await self.casa.engine.idle()

    async def _items(self) -> list[dict[str, Any]]:
        return (await self.people["Ana"].get("/api/conversa")).json()["items"]

    async def _post(self, path: str, given: dict[str, Any]) -> Any:
        answer = await self.people["Ana"].post(path, json=given)
        self._good(answer)
        return answer.json()

    def _good(self, answer: Any) -> None:
        if answer.status_code >= 300:
            raise RuntimeError(f"{answer.request.method} {answer.request.url.path}: {answer.status_code} {answer.text[:300]}")


def alike(one: str, other: str) -> bool:
    return normalize(one) in normalize(other) or normalize(other) in normalize(one)


def _shown(one: dict[str, Any]) -> str:
    counts = ", ".join(f"{one[name]} {name}" for name in ("count", "right", "corrected", "added", "waits", "out", "absent", "not_come") if one[name])
    files = "; ".join(f"{file['conta']} {file['first']}..{file['last']} {file['count']} off {file['off']} missed {len(file['missed'])}" for file in one["extratos"])
    asked = "; ".join(f"{file['file']} asks {file['asks']}" for file in one["readings"])
    return f"conferência {one['step']}: {counts} | {files} {asked}"


def _all_of(page: dict[str, Any]) -> list[str]:
    out = []
    for one in page["movimentos"]:
        entry = one["entry"]
        is_now = f"{entry['kind']} {entry['counterparty']} / {entry['category']} / {entry['date']} / {entry['person']}" if entry else ""
        why = f"{one['doubt']['why']} {one['doubt']['counterparty']}" if one["doubt"] else ""
        out.append(f"{one['date']} {one['way']:3} {one['amount']:>9} {one['text'][:60]!r} {one['parcela'] or ''} -> {one['came']} {is_now}{why}")
    out += [f"asks: {one['said']} {[answer['label'] for answer in one['answers']]}" for one in page["questions"]]
    return out + [f"not on the extrato: {one['entry']['counterparty']} {one['entry']['amount']}" for one in page["absent"]]


def _item(one: dict[str, Any]) -> str:
    if one["conferencia"]:
        return _shown(one["conferencia"])
    entry = one["entry"] or one["pending"]
    if entry:
        return f"{one['done'] if 'done' in one else 'lançamento'}: {entry['kind']} {entry['amount']} {entry['counterparty']} / {entry['category']}"
    return one["text"]
