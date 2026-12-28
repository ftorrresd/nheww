"""The actions the model can take. Each tool is an argument model plus a handler.

The model's arguments are validated here, never trusted: a bad call comes back to the model as
an error message it can correct, and every call (good or bad) is written to the audit log.

Three tools destroy something: deleting an entry, merging categories, deleting a memory note.
Calling one of them executes nothing. The call is checked, described in plain words and parked
in `RunState.pending`; the gate then asks the person for the access key and a typed "sim", and
only after both does `execute_destructive` run it. The model has no way around that.

Descriptions, errors and statuses are read by the model, so they are in English. The texts
kept in `RunState.changes`, the summaries of pending operations and the receipt caption are
read by people, so they are in pt-BR.
"""

from __future__ import annotations

import datetime as dt
import inspect
import json
import logging
import re
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, ValidationError, WithJsonSchema

from .config import Settings
from .db import QueryRejected
from .documents import MAX_LINES
from .models import Change, OutFile, OutItem, OutQuestion, User
from .prompts import LEDGER_SCHEMA
from .store import Store, StoreError
from .text import METHOD_NAMES, fmt_money, normalize, parse_amount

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


def _line_numbers(value: Any) -> list[int]:
    """ "12-14, 16" -> [12, 13, 14, 16]. A number or a list of numbers is taken as well."""
    if isinstance(value, int) and not isinstance(value, bool):
        value = str(value)
    if isinstance(value, list):
        value = ",".join(str(item) for item in value)
    numbers: set[int] = set()
    for part in str(value).split(","):
        found = re.fullmatch(r"\s*(\d{1,6})\s*(?:-\s*(\d{1,6})\s*)?", part)
        first, last = (int(found[1]), int(found[2] or found[1])) if found else (1, 0)
        if last < first or last - first > MAX_LINES:
            raise ValueError('line numbers look like "12" or "12-14, 16"')
        numbers.update(range(first, last + 1))
    return sorted(numbers)


Lines = Annotated[list[int], BeforeValidator(_line_numbers), WithJsonSchema({"type": "string"})]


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
    counterparty: str = Field(
        min_length=1,
        max_length=80,
        description="The shop, company or person that was paid, or that paid: its short "
        "everyday name. For a known counterparty, its name exactly as listed. If it is not "
        "known and cannot be inferred, do not call this tool: ask the person first.",
    )
    category: str = Field(
        min_length=1,
        max_length=60,
        description="An existing category, or the name of a new one. If it cannot be inferred, "
        "do not call this tool: ask the person first.",
    )
    category_description: str | None = Field(
        None, description="One line, in Portuguese; only when creating a new category."
    )
    method: Method = Field("unknown", description="Payment method; unknown if it cannot be told.")
    person: str | None = Field(
        None, description="Who paid or received. Empty = whoever sent the message."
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
    lines: Lines | None = Field(
        None,
        description="Only for an entry read from a PDF whose lines are numbered in the context: "
        'the numbers of the lines it is written on, such as "12" or "12-14, 16". With it, '
        "receipt is the attachment number of that PDF.",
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
    person: str | None = Field(None, description="Who paid or received.")
    counterparty: str | None = Field(
        None,
        min_length=1,
        max_length=80,
        description="Who was paid, or who paid. It can be changed, never removed.",
    )
    installments: int | None = Field(None, ge=1, le=120)
    notes: str | None = Field(
        None, max_length=500, description='Replaces the notes of the entry; "" removes them.'
    )
    receipt: int | None = None


_NEEDS_AUTHORIZATION = (
    " DESTRUCTIVE: calling this executes nothing. The system itself asks the person for "
    "authorization, executes the operation and reports the result. Call it once and end your turn."
)


class DeleteTransaction(_Args):
    __doc__ = "Requests the deletion of an entry (it leaves every total)." + _NEEDS_AUTHORIZATION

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
    person: str | None = None
    kind: Kind | None = None
    method: Method | None = None
    include_deleted: bool = False
    limit: int = Field(20, ge=1, le=50)


class QueryLedger(_Args):
    __doc__ = (
        "Runs ONE read-only SQL query (SELECT) on the ledger and returns up to 200 rows. Every "
        "number in answers and reports comes from here.\n\n" + LEDGER_SCHEMA
    )

    sql: str = Field(description="A single SELECT (or WITH ... SELECT) in SQLite SQL.")


class EntrySoFar(_Args):
    """What is already known of an entry that cannot be recorded yet. Leave out what is not \
known."""

    kind: Kind | None = None
    amount: Amount | None = None
    date: dt.date | None = Field(
        None, description="The day it happened, YYYY-MM-DD, only when it is not the message's."
    )
    counterparty: str | None = Field(None, max_length=80, description="Who was paid, or who paid.")
    category: str | None = Field(None, max_length=60)
    method: Method | None = None


class AskQuestion(_Args):
    """Asks the person a question and keeps this conversation open for the answer. It is the \
only way to wait for an answer: without it the conversation closes when your turn ends. At most \
one question per turn. If it is the only thing you do in a turn (nothing recorded, changed or \
found in the ledger), calling it ends the turn at once and the question is the only message \
the person gets: put in it everything they need to answer."""

    question: str = Field(min_length=1, max_length=500, description="In Portuguese.")
    options: list[Annotated[str, Field(min_length=1, max_length=40)]] = Field(
        default_factory=list,
        max_length=8,
        description="Possible answers, in Portuguese; they become buttons.",
    )
    transaction_id: int | None = Field(
        None, description="The recorded entry the question is about."
    )
    entry: EntrySoFar | None = Field(
        None,
        description="Whenever the question is about an entry you cannot record yet (who was "
        "paid, what it was for or the amount is missing): what you already know of it. The "
        "system shows it above the question as the entry's list, with what is missing marked "
        "as still to be given.",
    )


class SendReceipt(_Args):
    """Re-sends to the person the receipt (photo or PDF) of an entry."""

    transaction_id: int


class SetLinesAside(_Args):
    """Accounts for lines of the document that lead to no new entry. Call it once per reason, \
with all the lines it applies to."""

    lines: Lines = Field(description='The numbers of the lines, such as "1-6, 9".')
    reason: Literal["not_an_entry", "already_recorded", "needs_person"] = Field(
        description="not_an_entry = a heading, a total, a balance, an address: no purchase, "
        "payment or income of its own. already_recorded = the ledger already has it: pass its "
        "number in entry. needs_person = it is an entry, but it cannot be recorded without "
        "something only the person knows: say what in note."
    )
    entry: int | None = Field(
        None, description="already_recorded: the number of the entry the ledger has."
    )
    note: str | None = Field(
        None,
        max_length=200,
        description="needs_person: what is missing, in Portuguese, in a few words. The person "
        "reads it next to the line.",
    )


class RenameCategory(_Args):
    """Renames a category; all its entries follow."""

    category: str
    new_name: str = Field(min_length=1, max_length=60)
    description: str | None = None


class MergeCategories(_Args):
    __doc__ = (
        "Requests the merge of two categories: the entries of source move to target and source "
        "ceases to exist." + _NEEDS_AUTHORIZATION
    )

    source: str
    target: str


class Remember(_Args):
    """Stores a lasting fact or preference of the household in memory."""

    text: str = Field(min_length=1, max_length=300, description="In Portuguese.")


class Forget(_Args):
    __doc__ = "Requests the deletion of a memory note." + _NEEDS_AUTHORIZATION

    note_id: int


@dataclass
class RunState:
    """What one agent run is working on and what it has produced so far."""

    thread_id: int
    user: User  # who the run is for
    # When the message being answered was sent, in the household's time zone. It is the input
    # timestamp of every entry this run records, and their default for when they happened.
    input_at: dt.datetime
    outbox: list[OutItem] = field(default_factory=list)
    # What was saved, in order (pt-BR): shown to the person when the run fails, as lines, and
    # sent to the other users, the entries as their cards.
    changes: list[Change] = field(default_factory=list)
    # The entries this run recorded, changed or restored, by number, each as it is now and with
    # what was done to it ("done"). Their cards go into the reply, whatever the model writes:
    # nothing is written to the ledger without the person being shown it.
    entries: dict[int, dict[str, Any]] = field(default_factory=dict)
    # Destructive operations the model asked for. Nothing in here has been executed.
    pending: list[dict[str, Any]] = field(default_factory=list)
    # A lookup (find_transactions, query_ledger) returned something: the run may have an answer
    # to give, whatever else it does.
    found: bool = False
    # The document this run works through a part of; None in an ordinary run.
    document: int | None = None
    # A question was asked before anything was recorded or changed, and not about an existing
    # entry: nothing is recorded in the rest of the run.
    asked_first: bool = False


def _schema(model: type[BaseModel]) -> dict[str, Any]:
    """A compact JSON Schema for the model: no titles, refs inlined, Optional[X] shown as X."""
    raw = model.model_json_schema()
    defs = raw.pop("$defs", {})

    def clean(node: Any) -> Any:
        if isinstance(node, list):
            return [clean(item) for item in node]
        if not isinstance(node, dict):
            return node
        if "anyOf" in node:
            variants = [v for v in node["anyOf"] if v != {"type": "null"}]
            if len(variants) == 1:
                node = {**{k: v for k, v in node.items() if k != "anyOf"}, **variants[0]}
        if "$ref" in node:
            # The definition, with what the field says about itself (its description) on top.
            definition = defs[node["$ref"].rsplit("/", 1)[-1]]
            node = {**definition, **{k: v for k, v in node.items() if k != "$ref"}}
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
    "send_receipt": SendReceipt,
    "set_lines_aside": SetLinesAside,
    "rename_category": RenameCategory,
    "merge_categories": MergeCategories,
    "remember": Remember,
    "forget": Forget,
}
# The tools that destroy something. The model can only request them; see the module docstring.
DESTRUCTIVE = ("delete_transaction", "merge_categories", "forget")

# What a run on a part of a document can do. It answers nobody and asks nobody: that is for the
# ordinary run that follows the last part, which has every tool but set_lines_aside.
_DOCUMENT_TOOLS = ("record_transaction", "set_lines_aside", "find_transactions", "query_ledger")

# Said to the model with every entry it saves, at the moment it is about to write its reply.
SHOWN = (
    "The system shows this entry to the person under the first paragraph of your reply, as a "
    "list: who was paid or who paid, amount, date, category, payment method, number. Do not "
    "write those values or the number again."
)


def describe_entry(tx: dict) -> str:
    """One entry in plain words (pt-BR): what, with whom, how much, how, in which category.
    The counterparty is named unless the description already does: "Almoço (Sabor Mineiro)",
    but "Almoço no Sabor Mineiro" and "Uber" as they are."""
    what, who = tx["description"], tx.get("counterparty")
    if who and normalize(who) not in normalize(what):
        what = f"{what} ({who})"
    parts = [fmt_money(tx["amount"], tx["currency"])]
    if tx["method"] in METHOD_NAMES:
        parts.append(METHOD_NAMES[tx["method"]])
    if tx["category"]:
        parts.append(tx["category"])
    return f"{what} — {', '.join(parts)}"


def entry_change(done: str, tx: dict) -> Change:
    """What was done to an entry ("registrado", "atualizado", "restaurado", "excluído"), with
    the entry as it was left."""
    return Change(f"Lançamento #{tx['id']} {done}: {describe_entry(tx)}", tx, done)


async def execute_destructive(store: Store, operation: dict[str, Any]) -> Change:
    """Carry out one authorized destructive operation and say, in pt-BR, what was done.

    Only the gate calls this, after the access key and the typed confirmation. Raises
    StoreError when the target is gone in the meantime.
    """
    tool, args = operation["tool"], operation["args"]
    if tool == "delete_transaction":
        current = await store.get_transaction(args["transaction_id"])
        if current is None or current["status"] != "confirmed":
            raise StoreError(f"Entry #{args['transaction_id']} is no longer there.")
        await store.set_transaction_status(args["transaction_id"], "void")
        return entry_change("excluído", current)
    if tool == "merge_categories":
        result = await store.merge_categories(args["source"], args["target"])
        return Change(
            f"Categoria {result['removed']} incorporada a {result['into']} "
            f"({result['moved']} lançamentos)"
        )
    if tool == "forget":
        note = await store.get_note(args["note_id"])
        if note is None or not await store.delete_note(args["note_id"]):
            raise StoreError(f"Note {args['note_id']} is no longer there.")
        return Change(f"Nota de memória apagada: {note['text']}")
    raise StoreError(f"{tool} is not a destructive operation.")


class Toolbox:
    def __init__(self, store: Store, settings: Settings, run: RunState, users: list[User]) -> None:
        self.store = store
        self.settings = settings
        self.run = run
        self.users = users
        self.calls = 0

    @property
    def halted(self) -> bool:
        """True once a destructive operation was requested: the run stops there, so the model
        writes nothing about an operation that has not happened."""
        return bool(self.run.pending)

    @property
    def only_asked(self) -> bool:
        """True when a question is all the run has to show for itself: nothing recorded or
        changed, nothing found in the ledger that it might be about to report, and nothing else
        to send. The run stops there and the question is the whole message. Left to go on, the
        model says the question a second time as a sentence of its own, or goes on to record
        the entry it has just asked about with an answer nobody gave."""
        return (
            not self.run.changes
            and not self.run.found
            and len(self.run.outbox) == 1
            and isinstance(self.run.outbox[0], OutQuestion)
        )

    @property
    def _offered(self) -> dict[str, type[_Args]]:
        in_document = self.run.document is not None
        return {
            name: model
            for name, model in _TOOLS.items()
            if (name in _DOCUMENT_TOOLS if in_document else name != "set_lines_aside")
        }

    @property
    def schemas(self) -> list[dict[str, Any]]:
        names = [u.name for u in self.users if u.name]
        tools = []
        for name, model in self._offered.items():
            parameters = _schema(model)
            if "person" in parameters["properties"] and names:
                parameters["properties"]["person"]["enum"] = names  # only people who exist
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
        model = self._offered.get(name)
        ok = False
        try:
            if model is None:
                raise StoreError(f"Unknown tool: {name}.")
            args = model.model_validate_json(arguments or "{}")
            if name in DESTRUCTIVE:
                result = await self._request_authorization(name, args)
            else:
                result = await getattr(self, f"_{name}")(args)
            ok = result.get("ok", True) is not False
        except ValidationError as exc:
            problems = "; ".join(
                f"{'.'.join(str(p) for p in e['loc']) or 'arguments'}: {e['msg']}"
                for e in exc.errors()
            )
            result = {"ok": False, "error": f"Invalid arguments: {problems}"}
        except (StoreError, QueryRejected) as exc:
            result = {"ok": False, "error": str(exc)}
        except Exception:
            log.exception("tool %s crashed", name)
            result = {"ok": False, "error": "Internal error while running the tool."}
        text = json.dumps(result, ensure_ascii=False, default=str)
        try:
            logged = json.loads(arguments or "{}")
        except ValueError:
            logged = {"raw": arguments}
        await self.store.audit(self.run.thread_id, self.run.user.id, name, logged, ok, text)
        return text

    # --- destructive operations: requested here, executed only by the gate ------------------------

    async def _request_authorization(self, name: str, args: _Args) -> dict:
        if not self.run.pending and await self.store.pending_authorization(
            self.run.user.id, dt.datetime.now(dt.UTC)
        ):
            raise StoreError(
                "This person already has another operation waiting for their authorization. "
                "Tell them to authorize or cancel that one first; nothing was requested now."
            )
        summary = await self._describe(name, args)
        self.run.pending.append(
            {"tool": name, "args": args.model_dump(mode="json"), "summary": summary}
        )
        return {
            "ok": True,
            "status": "authorization_required",
            "detail": "NOT executed. The system now asks the person for authorization, executes "
            "the operation itself if they give it, and reports the result. Your turn ends here.",
        }

    async def _describe(self, name: str, args: Any) -> str:
        """Check that the target exists and say in pt-BR what the operation would do."""
        if name == "delete_transaction":
            tx = await self.store.get_transaction(args.transaction_id)
            if tx is None:
                raise StoreError(f"Entry #{args.transaction_id} does not exist.")
            if tx["status"] != "confirmed":
                raise StoreError(f"Entry #{args.transaction_id} is already deleted.")
            day = dt.date.fromisoformat(tx["date"])
            return f"Excluir o lançamento #{tx['id']}: {describe_entry(tx)}, em {day:%d/%m/%Y}"
        if name == "merge_categories":
            source = await self.store.get_category(args.source)
            target = await self.store.get_category(args.target)
            if source is None or target is None:
                missing = args.source if source is None else args.target
                raise StoreError(f"Category {missing!r} does not exist.")
            if source["name"] == target["name"]:
                raise StoreError("Both names refer to the same category.")
            return (
                f"Incorporar a categoria {source['name']} ({source['entries']} lançamentos) à "
                f"categoria {target['name']}; a categoria {source['name']} deixa de existir"
            )
        note = await self.store.get_note(args.note_id)
        if note is None:
            raise StoreError(f"Note {args.note_id} does not exist.")
        return f"Apagar a nota de memória: {note['text']}"

    # --- helpers ---------------------------------------------------------------------------------

    def _person(self, name: str | None) -> User:
        if not name:
            return self.run.user
        wanted = normalize(name).lstrip("@")
        for user in self.users:
            candidates = {normalize(user.name or ""), normalize((user.name or "").split()[0])}
            if wanted in candidates:
                return user
        known = ", ".join(u.name for u in self.users if u.name)
        raise StoreError(f"Unknown person {name!r}. The registered people are: {known}.")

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
        self.run.changes.append(entry_change(done, tx))
        # An entry recorded and then corrected in the same run is, to the person, recorded.
        first = self.run.entries.get(tx["id"], {}).get("done", done)
        self.run.entries[tx["id"]] = tx | {"done": first}

    # --- handlers --------------------------------------------------------------------------------

    async def _record_transaction(self, a: RecordTransaction) -> dict:
        if self.run.asked_first:
            # The run began by asking about something that is not recorded: as a rule, what
            # this entry still lacks. The model has gone on to record such an entry in the
            # same run, with a name out of its own instructions.
            raise StoreError(
                "You have just asked the person about something that is not recorded yet. "
                "Nothing is recorded on a guess: end your turn now, and record when the answer "
                "arrives."
            )
        person = self._person(a.person)
        if self.run.document is not None and not a.lines:
            raise StoreError(
                "Say in `lines` which lines of the document this entry is written on. Only what "
                "is in the document is recorded now."
            )
        receipt = self.run.document or await self._receipt(a.receipt)
        if a.lines and receipt is None:
            raise StoreError("Pass in `receipt` the attachment those lines belong to.")
        when = self._when(a.date, a.time)
        # Checking for an equal entry and saving are one step: runs of different people happen
        # at the same time, and two of them may be reporting the same purchase.
        async with self.store.recording:
            if not a.allow_duplicate:
                candidates = await self.store.find_duplicates(
                    a.kind, a.amount, when.date(), receipt if a.lines else None
                )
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
                user_id=person.id,
                category_id=category_id,
                installments=a.installments,
                notes=a.notes,
                thread_id=self.run.thread_id,
                attachment_id=receipt,
                document_lines=a.lines,
                created_by=self.run.user.id,
            )
        if self.run.document is not None:
            # Hundreds of these may follow one another: the answer is as short as it can be.
            return {"ok": True, "entry": tx["id"], "category": category}
        self._log_change("registrado", tx)
        return {
            "ok": True,
            "transaction": tx,
            "category": category,
            "category_created": created,
            "shown": SHOWN,
        }

    async def _update_transaction(self, a: UpdateTransaction) -> dict:
        # Before anything else: a refused correction must not leave a new category behind.
        self.store.refuse_deleted(a.transaction_id)
        given = {k: getattr(a, k) for k in a.model_fields_set if getattr(a, k) is not None}
        given.pop("transaction_id", None)
        description = given.pop("category_description", None)
        day, time = given.pop("date", None), given.pop("time", None)
        changes: dict[str, Any] = {}
        for key, value in given.items():
            if key == "category":
                changes["category_id"] = (await self.store.resolve_category(value, description))[0]
            elif key == "person":
                changes["user_id"] = self._person(value).id
            elif key == "receipt":
                changes["attachment_id"] = await self._receipt(value)
            elif key == "notes":
                changes[key] = value or None  # an empty string removes them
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
        return {"ok": True, "transaction": tx, "shown": SHOWN}

    async def _restore_transaction(self, a: RestoreTransaction) -> dict:
        tx = await self.store.set_transaction_status(a.transaction_id, "confirmed")
        if tx is None:
            raise StoreError(f"Entry #{a.transaction_id} does not exist.")
        self._log_change("restaurado", tx)
        return {"ok": True, "transaction": tx, "shown": SHOWN}

    async def _find_transactions(self, a: FindTransactions) -> dict:
        person = self._person(a.person) if a.person else None
        rows = await self.store.find_transactions(
            text=a.text,
            date_from=a.date_from,
            date_to=a.date_to,
            category=a.category,
            user_id=person.id if person else None,
            kind=a.kind,
            method=a.method,
            include_void=a.include_deleted,
            limit=a.limit,
        )
        self.run.found = self.run.found or bool(rows)
        return {"ok": True, "count": len(rows), "transactions": rows}

    async def _query_ledger(self, a: QueryLedger) -> dict:
        result = await self.store.db.query_readonly(a.sql)
        self.run.found = self.run.found or bool(result["rows"])
        return {"ok": True, **result}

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
        entry = None
        if a.entry is not None and a.transaction_id is None:
            # With nothing said about when, an entry gets the day its message was sent.
            day = a.entry.date or self.run.input_at.date()
            entry = a.entry.model_dump() | {"currency": self.settings.currency, "date": day}
        self.run.outbox.append(OutQuestion(a.question, list(a.options), a.transaction_id, entry))
        self.run.asked_first = not self.run.changes and a.transaction_id is None
        return {
            "ok": True,
            "status": "The question will be sent as a message of its own, after your reply, and "
            "this conversation stays open for the answer. End your turn now: the reply confirms "
            "what you recorded or changed, or answers what was asked, and does not announce, "
            "explain or repeat the question. Record nothing about what you asked until the "
            "answer arrives.",
        }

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

    async def _set_lines_aside(self, a: SetLinesAside) -> dict:
        if self.run.document is None:
            raise StoreError("There is no document to set lines of aside.")
        if a.reason == "already_recorded" and (
            a.entry is None or await self.store.get_transaction(a.entry) is None
        ):
            raise StoreError("Pass in `entry` the number of the entry the ledger already has.")
        if a.reason == "needs_person" and not a.note:
            raise StoreError("Say in `note`, in Portuguese, what is missing.")
        outcome = {
            "not_an_entry": "nothing",
            "already_recorded": "existing",
            "needs_person": "pending",
        }[a.reason]
        await self.store.settle_lines(
            self.run.document,
            a.lines,
            outcome,
            entry=a.entry if a.reason == "already_recorded" else None,
            note=a.note if a.reason == "needs_person" else None,
        )
        return {"ok": True}

    async def _rename_category(self, a: RenameCategory) -> dict:
        result = await self.store.rename_category(a.category, a.new_name, a.description)
        self.run.changes.append(Change(f"Categoria {a.category} renomeada para {result['name']}"))
        return {"ok": True, **result}

    async def _remember(self, a: Remember) -> dict:
        note_id = await self.store.add_note(a.text, self.run.user.id)
        self.run.changes.append(Change(f"Nota de memória registrada: {a.text}"))
        return {"ok": True, "note_id": note_id}
