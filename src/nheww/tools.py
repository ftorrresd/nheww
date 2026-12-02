"""The actions the model can take. Each tool is an argument model plus a handler.

The model's arguments are validated here, never trusted: a bad call comes back to the model as
an error message it can correct, and every call (good or bad) is written to the audit log.

Descriptions, errors and statuses are read by the model, so they are in English. The texts
kept in `RunState.changes` and the receipt caption are read by the couple, so they are in pt-BR.
"""

from __future__ import annotations

import datetime as dt
import inspect
import json
import logging
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, ValidationError, WithJsonSchema

from .charts import ChartError, render_chart
from .config import Settings
from .db import QueryRejected
from .models import Member, OutChart, OutFile, OutItem, OutQuestion
from .prompts import LEDGER_SCHEMA
from .store import Store, StoreError
from .text import fmt_money, normalize, parse_amount

log = logging.getLogger(__name__)

Kind = Literal["expense", "income", "transfer"]
Method = Literal[
    "pix",
    "ted",
    "bank_transfer",
    "credit_card",
    "debit_card",
    "cash",
    "boleto",
    "direct_debit",
    "voucher",
    "other",
    "unknown",
]
Amount = Annotated[
    Decimal,
    BeforeValidator(parse_amount),
    WithJsonSchema({"type": "number", "description": "Positive amount, e.g. 45.9"}),
]


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class RecordTransaction(_Args):
    """Records an entry (expense, income or transfer) in the household ledger. Returns the \
saved entry with its number, or possible_duplicate (nothing saved) when an equal one already \
exists."""

    kind: Kind = Field(
        description="expense = spending; income = money received; transfer = money that only "
        "changed place."
    )
    amount: Amount
    date: dt.date | None = Field(
        None,
        description="The day it happened, YYYY-MM-DD, when the receipt or the message says. "
        "Empty = the day the message was sent.",
    )
    time: dt.time | None = Field(
        None,
        description="The time of day it happened, HH:MM (24h), only when the receipt or the "
        "message says. Empty = the time the message was sent. Never guess it.",
    )
    description: str = Field(
        min_length=1, max_length=200, description="Short and recognizable, in Portuguese."
    )
    category: str = Field(
        min_length=1, max_length=60, description="An existing category, or the name of a new one."
    )
    category_description: str | None = Field(
        None, description="One line, in Portuguese; only when creating a new category."
    )
    method: Method = Field("unknown", description="Payment method; unknown if it cannot be told.")
    member: str | None = Field(
        None, description="Who paid or received. Empty = whoever sent the message."
    )
    counterparty: str | None = Field(
        None, description="The shop, company or person on the other side."
    )
    installments: int | None = Field(
        None, ge=1, le=120, description="Credit card installments, if any."
    )
    notes: str | None = Field(
        None,
        max_length=500,
        description="Anything worth keeping that has no field of its own, in Portuguese.",
    )
    receipt: int | None = Field(
        None, description="Number of the attachment (#) that documents this entry."
    )
    allow_duplicate: bool = Field(
        False, description="true only after confirming it is not a repeat."
    )


class UpdateTransaction(_Args):
    """Corrects or completes an existing entry. Pass only the fields that change."""

    transaction_id: int
    kind: Kind | None = None
    amount: Amount | None = None
    date: dt.date | None = Field(None, description="New day, YYYY-MM-DD. The time of day is kept.")
    time: dt.time | None = Field(None, description="New time of day, HH:MM. The day is kept.")
    description: str | None = Field(None, min_length=1, max_length=200)
    category: str | None = Field(None, min_length=1, max_length=60)
    category_description: str | None = None
    method: Method | None = None
    member: str | None = None
    counterparty: str | None = Field(None, description='"" removes it.')
    installments: int | None = Field(None, ge=1, le=120)
    notes: str | None = Field(
        None, max_length=500, description='Replaces the notes of the entry; "" removes them.'
    )
    receipt: int | None = None


class DeleteTransaction(_Args):
    """Deletes an entry (it leaves the reports but can be restored)."""

    transaction_id: int
    reason: str = Field(description="Why it is being deleted, in a few words.")


class RestoreTransaction(_Args):
    """Restores a deleted entry."""

    transaction_id: int


class FindTransactions(_Args):
    """Looks up entries (most recent first) to check, correct or delete. For sums and reports \
use query_ledger."""

    text: str | None = Field(
        None, description="Part of the description, of the merchant's name or of the notes."
    )
    date_from: dt.date | None = None
    date_to: dt.date | None = None
    category: str | None = None
    member: str | None = None
    kind: Kind | None = None
    method: Method | None = None
    include_deleted: bool = False
    limit: int = Field(20, ge=1, le=50)


class QueryLedger(_Args):
    __doc__ = (
        "Runs ONE read-only SQL query (SELECT) on the ledger and returns up to 200 rows. Every "
        "number in answers and reports comes from here.\n\n" + LEDGER_SCHEMA
    )

    sql: str = Field(description="A single SELECT (or WITH ... SELECT) in Postgres SQL.")


class AskQuestion(_Args):
    """Asks a question in the group and ends your turn. At most one question per turn."""

    question: str = Field(min_length=1, max_length=500, description="In Portuguese.")
    options: list[Annotated[str, Field(min_length=1, max_length=40)]] = Field(
        default_factory=list,
        max_length=8,
        description="Possible answers, in Portuguese; they become buttons.",
    )
    to: str | None = Field(None, description="Who should answer. Empty = either of them.")
    transaction_id: int | None = Field(None, description="The entry the question is about.")


class ChartSeries(_Args):
    name: str
    values: list[float]


class SendChart(_Args):
    """Sends a chart to the group. bar = ranked bars (e.g. spending by category); columns = \
columns per period, up to 3 series (e.g. income vs expenses per month); line = a trend over \
time, up to 6 series. The values come from query_ledger. The title, labels and series names are \
shown to the couple: write them in Portuguese."""

    kind: Literal["bar", "columns", "line"]
    title: str = Field(min_length=1, max_length=80)
    subtitle: str | None = Field(
        None, max_length=100, description="The period and the total, for example."
    )
    labels: list[str] = Field(
        min_length=1, description="Categories (bar) or periods in order (columns, line)."
    )
    series: list[ChartSeries] = Field(
        min_length=1, description="Each series has one value per label."
    )
    unit: Literal["money", "number", "percent"] = "money"
    show_share: bool = Field(
        False, description="bar: show each bar's % of the total (parts of a whole)."
    )


class SendReceipt(_Args):
    """Re-sends to the group the receipt (photo or PDF) of an entry."""

    transaction_id: int


class RenameCategory(_Args):
    """Renames a category; all its entries follow."""

    category: str
    new_name: str = Field(min_length=1, max_length=60)
    description: str | None = None


class MergeCategories(_Args):
    """Merges two categories: the entries of source move to target and source ceases to exist."""

    source: str
    target: str


class Remember(_Args):
    """Stores a lasting fact or preference of the household in memory."""

    text: str = Field(min_length=1, max_length=300, description="In Portuguese.")


class Forget(_Args):
    """Deletes a memory note."""

    note_id: int


@dataclass
class RunState:
    """What one agent run is working on and what it has produced so far."""

    thread_id: int
    chat_id: int
    member: Member | None  # who triggered the run; None for scheduled tasks
    # When the message being answered was sent, in the household's time zone. It is the input
    # timestamp of every entry this run records, and their default for when they happened.
    input_at: dt.datetime
    outbox: list[OutItem] = field(default_factory=list)
    # Plain-language record of what was saved, shown to the couple if the run fails (pt-BR).
    changes: list[str] = field(default_factory=list)


def _schema(model: type[BaseModel]) -> dict[str, Any]:
    """A compact JSON Schema for the model: no titles, refs inlined, Optional[X] shown as X."""
    raw = model.model_json_schema()
    defs = raw.pop("$defs", {})

    def clean(node: Any) -> Any:
        if isinstance(node, list):
            return [clean(item) for item in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            return clean(defs[node["$ref"].rsplit("/", 1)[-1]])
        if "anyOf" in node:
            variants = [v for v in node["anyOf"] if v != {"type": "null"}]
            if len(variants) == 1:
                node = {**{k: v for k, v in node.items() if k != "anyOf"}, **variants[0]}
        cleaned = {}
        for key, value in node.items():
            if key == "properties":  # keys here are field names, not schema keywords
                cleaned[key] = {name: clean(prop) for name, prop in value.items()}
            elif key != "title" and not (key == "default" and value is None):
                cleaned[key] = clean(value)
        return cleaned

    schema = clean(raw)
    schema.pop("description", None)
    return schema


_TOOLS: dict[str, type[_Args]] = {
    "record_transaction": RecordTransaction,
    "update_transaction": UpdateTransaction,
    "delete_transaction": DeleteTransaction,
    "restore_transaction": RestoreTransaction,
    "find_transactions": FindTransactions,
    "query_ledger": QueryLedger,
    "ask_question": AskQuestion,
    "send_chart": SendChart,
    "send_receipt": SendReceipt,
    "rename_category": RenameCategory,
    "merge_categories": MergeCategories,
    "remember": Remember,
    "forget": Forget,
}
_MEMBER_FIELDS = ("member", "to")


class Toolbox:
    def __init__(
        self, store: Store, settings: Settings, run: RunState, members: list[Member]
    ) -> None:
        self.store = store
        self.settings = settings
        self.run = run
        self.members = members
        self.calls = 0

    @property
    def schemas(self) -> list[dict[str, Any]]:
        names = [m.name for m in self.members]
        tools = []
        for name, model in _TOOLS.items():
            parameters = _schema(model)
            for key in _MEMBER_FIELDS:  # the model may only name people who exist
                if key in parameters["properties"] and names:
                    parameters["properties"][key]["enum"] = names
            tools.append(
                {
                    "type": "function",
                    "function": {
                        "name": name,
                        "description": inspect.cleandoc(model.__doc__ or ""),
                        "parameters": parameters,
                    },
                }
            )
        return tools

    async def call(self, name: str, arguments: str) -> str:
        """Run one tool call and return the JSON the model reads back."""
        self.calls += 1
        model = _TOOLS.get(name)
        ok = False
        try:
            if model is None:
                raise StoreError(f"Unknown tool: {name}.")
            args = model.model_validate_json(arguments or "{}")
            result = await getattr(self, f"_{name}")(args)
            ok = result.get("ok", True) is not False
        except ValidationError as exc:
            problems = "; ".join(
                f"{'.'.join(str(p) for p in e['loc']) or 'arguments'}: {e['msg']}"
                for e in exc.errors()
            )
            result = {"ok": False, "error": f"Invalid arguments: {problems}"}
        except (StoreError, ChartError, QueryRejected) as exc:
            result = {"ok": False, "error": str(exc)}
        except Exception:
            log.exception("tool %s crashed", name)
            result = {"ok": False, "error": "Internal error while running the tool."}
        text = json.dumps(result, ensure_ascii=False, default=str)
        try:
            logged = json.loads(arguments or "{}")
        except ValueError:
            logged = {"raw": arguments}
        member_id = self.run.member.id if self.run.member else None
        await self.store.audit(self.run.thread_id, member_id, name, logged, ok, text)
        return text

    # --- helpers ---------------------------------------------------------------------------------

    def _member(self, name: str | None) -> Member | None:
        if not name:
            return self.run.member
        wanted = normalize(name).lstrip("@")
        for member in self.members:
            candidates = {normalize(member.name), normalize(member.name.split()[0])}
            if member.username:
                candidates.add(member.username.lower())
            if wanted in candidates:
                return member
        known = ", ".join(m.name for m in self.members)
        raise StoreError(f"Unknown member {name!r}. The household members are: {known}.")

    async def _receipt(self, attachment_id: int | None) -> int | None:
        if attachment_id is None:
            return None
        attachment = await self.store.get_attachment(attachment_id)
        if attachment is None or attachment["thread_id"] != self.run.thread_id:
            raise StoreError(f"Attachment #{attachment_id} does not belong to this conversation.")
        return attachment_id

    def _when(self, day: dt.date | None, time: dt.time | None) -> dt.datetime:
        """When an entry happened: what is known, completed with the moment of the input.

        Nothing known gives exactly the input timestamp; a day without a time gives that day
        at the input's time of day; a time without a day gives that time on the input's day.
        """
        base = self.run.input_at
        if day is None and time is None:
            return base
        clock = time.replace(tzinfo=None) if time is not None else base.time()
        return dt.datetime.combine(day or base.date(), clock, tzinfo=base.tzinfo)

    def _log_change(self, done: str, tx: dict) -> None:
        money = fmt_money(tx["amount"], tx["currency"])
        self.run.changes.append(f"Lançamento #{tx['id']} {done}: {tx['description']} ({money})")

    # --- handlers --------------------------------------------------------------------------------

    async def _record_transaction(self, a: RecordTransaction) -> dict:
        member = self._member(a.member)
        receipt = await self._receipt(a.receipt)
        when = self._when(a.date, a.time)
        if not a.allow_duplicate:
            candidates = await self.store.find_duplicates(a.kind, a.amount, when.date())
            if candidates:
                return {
                    "ok": False,
                    "status": "possible_duplicate",
                    "candidates": candidates,
                    "hint": "Nothing was saved. If it is a different entry, call again with "
                    "allow_duplicate=true.",
                }
        category_id, category, created = await self.store.resolve_category(
            a.category, a.category_description
        )
        tx = await self.store.insert_transaction(
            kind=a.kind,
            amount=a.amount,
            currency=self.settings.currency,
            occurred_at=when,
            input_at=self.run.input_at,
            description=a.description,
            counterparty=a.counterparty,
            method=a.method,
            member_id=member.id if member else None,
            category_id=category_id,
            installments=a.installments,
            notes=a.notes,
            thread_id=self.run.thread_id,
            attachment_id=receipt,
            created_by=self.run.member.id if self.run.member else None,
        )
        self._log_change("registrado", tx)
        return {"ok": True, "transaction": tx, "category": category, "category_created": created}

    async def _update_transaction(self, a: UpdateTransaction) -> dict:
        given = {k: getattr(a, k) for k in a.model_fields_set if getattr(a, k) is not None}
        given.pop("transaction_id", None)
        description = given.pop("category_description", None)
        day, time = given.pop("date", None), given.pop("time", None)
        changes: dict[str, Any] = {}
        for key, value in given.items():
            if key == "category":
                changes["category_id"] = (await self.store.resolve_category(value, description))[0]
            elif key == "member":
                changes["member_id"] = self._member(value).id
            elif key == "receipt":
                changes["attachment_id"] = await self._receipt(value)
            elif key in ("notes", "counterparty"):
                changes[key] = value or None  # an empty string removes it
            else:
                changes[key] = value
        if not changes and day is None and time is None:
            raise StoreError("No field to change was given.")
        tx = await self.store.update_transaction(
            a.transaction_id,
            changes,
            day=day,
            time=time.replace(tzinfo=None) if time is not None else None,
        )
        if tx is None:
            raise StoreError(f"Entry #{a.transaction_id} does not exist.")
        self._log_change("atualizado", tx)
        return {"ok": True, "transaction": tx}

    async def _set_status(self, tx_id: int, status: str, verb: str) -> dict:
        tx = await self.store.set_transaction_status(tx_id, status)
        if tx is None:
            raise StoreError(f"Entry #{tx_id} does not exist.")
        self._log_change(verb, tx)
        return {"ok": True, "transaction": tx}

    async def _delete_transaction(self, a: DeleteTransaction) -> dict:
        return await self._set_status(a.transaction_id, "void", "excluído")

    async def _restore_transaction(self, a: RestoreTransaction) -> dict:
        return await self._set_status(a.transaction_id, "confirmed", "restaurado")

    async def _find_transactions(self, a: FindTransactions) -> dict:
        member = self._member(a.member) if a.member else None
        rows = await self.store.find_transactions(
            text=a.text,
            date_from=a.date_from,
            date_to=a.date_to,
            category=a.category,
            member_id=member.id if member else None,
            kind=a.kind,
            method=a.method,
            include_void=a.include_deleted,
            limit=a.limit,
        )
        return {"ok": True, "count": len(rows), "transactions": rows}

    async def _query_ledger(self, a: QueryLedger) -> dict:
        return {"ok": True, **await self.store.db.query_readonly(a.sql)}

    async def _ask_question(self, a: AskQuestion) -> dict:
        if any(isinstance(item, OutQuestion) for item in self.run.outbox):
            raise StoreError(
                "A question is already queued in this turn. Ask one at a time and wait for the "
                "answer."
            )
        if (
            a.transaction_id is not None
            and await self.store.get_transaction(a.transaction_id) is None
        ):
            raise StoreError(f"Entry #{a.transaction_id} does not exist.")
        to = self._member(a.to) if a.to else None
        self.run.outbox.append(OutQuestion(a.question, list(a.options), to, a.transaction_id))
        return {
            "ok": True,
            "status": "The question will be sent. End your turn; the answer arrives later.",
        }

    async def _send_chart(self, a: SendChart) -> dict:
        png = render_chart(
            a.kind,
            a.title,
            a.labels,
            [(s.name, s.values) for s in a.series],
            unit=a.unit,
            subtitle=a.subtitle,
            currency=self.settings.currency,
            show_share=a.show_share,
        )
        self.run.outbox.append(OutChart(png, a.title))
        return {"ok": True, "status": "The chart will be sent along with your reply."}

    async def _send_receipt(self, a: SendReceipt) -> dict:
        tx = await self.store.get_transaction(a.transaction_id)
        if tx is None:
            raise StoreError(f"Entry #{a.transaction_id} does not exist.")
        attachment = await self.store.get_attachment(tx["receipt"]) if tx["receipt"] else None
        if attachment is None:
            raise StoreError(f"Entry #{a.transaction_id} has no stored receipt.")
        caption = f"Comprovante do lançamento #{tx['id']}: {tx['description']}"
        self.run.outbox.append(OutFile(attachment["kind"], attachment["file_id"], caption))
        return {"ok": True, "status": "The receipt will be sent along with your reply."}

    async def _rename_category(self, a: RenameCategory) -> dict:
        result = await self.store.rename_category(a.category, a.new_name, a.description)
        self.run.changes.append(f"Categoria {a.category} renomeada para {result['name']}")
        return {"ok": True, **result}

    async def _merge_categories(self, a: MergeCategories) -> dict:
        result = await self.store.merge_categories(a.source, a.target)
        self.run.changes.append(f"Categoria {result['removed']} incorporada a {result['into']}")
        return {"ok": True, **result}

    async def _remember(self, a: Remember) -> dict:
        member_id = self.run.member.id if self.run.member else None
        return {"ok": True, "note_id": await self.store.add_note(a.text, member_id)}

    async def _forget(self, a: Forget) -> dict:
        if not await self.store.delete_note(a.note_id):
            raise StoreError(f"Note {a.note_id} does not exist.")
        return {"ok": True}
