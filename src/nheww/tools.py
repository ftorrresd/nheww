"""The actions the model can take. Each tool is an argument model plus a handler.

The model's arguments are validated here, never trusted: a bad call comes back to the model as
an error message it can correct, and every call (good or bad) is written to the audit log.

Nothing here destroys anything. An entry is excluded by a person, in the app (exclusion.py, which
nothing here imports): offer_exclusion only puts the entry in the conversa with the button.
Two categories are merged by a person too (categories.py): offer_merge puts the button there. And only
a person adds a category to the list: a name that is not on it is refused unless one of them chose it.
A fixo is created, changed and ended by a person as well (fixos.py): offer_fixo puts the button there.
Forgetting a note cannot be done yet, and the prompt has the model say so.

Descriptions, errors and statuses are read by the model, so they are in English. The texts
kept in `RunState.changes` and the receipt caption are read by people, so they are in pt-BR.
"""

from __future__ import annotations

import datetime as dt
import inspect
import json
import logging
import re
from dataclasses import dataclass, field, replace
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, ValidationError, WithJsonSchema

from . import previstos
from .config import Settings
from .confirming import Match, NotExpected, dismiss, match, settle
from .cotas import Cotas
from .db import QueryRejected
from .documents import MAX_LINES
from .models import (
    MAX_CATEGORY,
    MAX_CATEGORY_DESCRIPTION,
    MAX_COUNTERPARTY,
    MAX_DESCRIPTION,
    Change,
    OutExclusion,
    OutFile,
    OutFixo,
    OutItem,
    OutMerge,
    OutQuestion,
    User,
)
from .money import Figures, Money, Month, Part, Period
from .parcelas import MOST, AmountIs, Plan, plan
from .pending import alike, conflict
from .previstos import Previsto, Terms, month_of, months_after, offer_said
from .prompts import LEDGER_SCHEMA
from .store import IN_CATEGORIES, Store, StoreError, TooLate
from .text import METHOD_NAMES, amount_shown, normalize, parcelas_shown, parse_amount

log = logging.getLogger(__name__)

Kind = Literal["expense", "income", "transfer", "refund"]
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


Pending = Annotated[
    int, BeforeValidator(lambda value: str(value).strip().lstrip("Pp") or value)
]  # "P3" is 3
NO_PREVISTO = (0, "")


def _previsto(value: Any) -> tuple[int, str]:
    """ "F2 2026-12" -> (2, "2026-12"); 0 -> NO_PREVISTO."""
    said = str(value).strip()
    if said == "0":
        return NO_PREVISTO
    found = re.fullmatch(r"[Ff]?(\d{1,9})[\s/]+(\d{4}-(?:0[1-9]|1[0-2]))", said)
    if found is None:
        raise ValueError('a previsto looks like "F2 2026-12"')
    return int(found[1]), found[2]


PrevistoKey = Annotated[
    tuple[int, str], BeforeValidator(_previsto), WithJsonSchema({"type": "string"})
]
FixoNumber = Annotated[int, BeforeValidator(lambda value: str(value).strip().lstrip("Ff") or value)]
Lines = Annotated[list[int], BeforeValidator(_line_numbers), WithJsonSchema({"type": "string"})]


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class _Divided(_Args):
    """What was said of a purchase in installments. The program divides."""

    installments: int | None = Field(
        None, ge=1, le=MOST, description='How many the purchase was divided into: 10 for "em 10x".'
    )
    amount_is: AmountIs | None = Field(
        None,
        description="Only with installments: what `amount` is, as it was said. total = the whole "
        'purchase ("3.000 em 10x"); each = one installment ("10x de 300"); left = all that is still '
        "to be paid, with installments_left. Empty = total. Never multiply or divide it yourself.",
    )
    installment: int | None = Field(
        None,
        ge=1,
        le=MOST,
        description="Only for a line of a card bill or statement that is one installment: which one "
        '(3 for "3/10", with installments 10). Only that one is recorded, and `amount` is its own.',
    )
    installments_left: int | None = Field(
        None,
        ge=1,
        le=MOST,
        description="Only for a purchase that was already being paid: how many are still to come "
        '(4 for "faltam 4 de 10", with installments 10). Only those are recorded, the next one on '
        "`date`.",
    )
    purchase_date: dt.date | None = Field(
        None,
        description="With installment or installments_left: the day of the purchase itself, "
        "YYYY-MM-DD, when that is the day that was said or printed. The day of each installment "
        "follows from it: leave `date` empty.",
    )


_SAID_OF_PARCELAS = tuple(_Divided.model_fields)


class RecordTransaction(_Divided):
    """Records an entry (expense, income, transfer or refund) in the household ledger. Returns the \
saved entry with its number, or possible_duplicate (nothing saved) when an equal one already \
exists."""

    kind: Kind = Field(
        description="expense = spending; income = money received; transfer = money that only "
        "changed place; refund = money that a shop or company gave back for a purchase."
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
        min_length=1,
        max_length=MAX_DESCRIPTION,
        description="Short and recognizable, in Portuguese.",
    )
    counterparty: str = Field(
        min_length=1,
        max_length=MAX_COUNTERPARTY,
        description="The shop, company or person that was paid, or that paid: its short "
        "everyday name. For a known counterparty, its name exactly as listed. If it is not "
        "known and cannot be inferred, do not call this tool: ask the person first.",
    )
    category: str | None = Field(
        None,
        min_length=1,
        max_length=MAX_CATEGORY,
        description="A category of the list, by its name. An expense or a refund always has one: if none fits, "
        "or it cannot be inferred, ask the person first. For income or a transfer, empty when "
        "none fits. A name that is not on the list is taken only when a person chose it.",
    )
    category_description: str | None = Field(
        None,
        max_length=MAX_CATEGORY_DESCRIPTION,
        description="What belongs in it, in one line, in Portuguese; only with a new category that "
        "a person chose.",
    )
    method: Method = Field("unknown", description="Payment method; unknown if it cannot be told.")
    person: str | None = Field(
        None, description="Who paid or received. Empty = whoever sent the new message."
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
    pending: Pending | None = Field(
        None,
        description="The number of the pending entry that this one is, now that nothing is missing "
        "(3 for P3). Leave date, time and person empty then, unless they were said: they are the "
        "pending entry's own. 0 = it is none of the pending entries, however much it looks like "
        "one.",
    )
    previsto: PrevistoKey | None = Field(
        None,
        description='Only after possible_previsto and their answer: the previsto it is ("F2 2026-12"), or '
        "0 when it is another payment.",
    )


class UpdateTransaction(_Args):
    """Corrects or completes an existing entry. Pass only the fields that change."""

    transaction_id: int
    kind: Kind | None = None
    amount: Amount | None = None
    date: dt.date | None = Field(None, description="New day, YYYY-MM-DD. The time of day is kept.")
    time: dt.time | None = Field(None, description="New time of day, HH:MM. The day is kept.")
    description: str | None = Field(None, min_length=1, max_length=MAX_DESCRIPTION)
    category: str | None = Field(
        None,
        min_length=1,
        max_length=MAX_CATEGORY,
        description="A category of the list, or a new one that a person chose.",
    )
    category_description: str | None = Field(
        None, max_length=MAX_CATEGORY_DESCRIPTION, description="Only with a new category."
    )
    method: Method | None = None
    person: str | None = Field(None, description="Who paid or received.")
    counterparty: str | None = Field(
        None,
        min_length=1,
        max_length=MAX_COUNTERPARTY,
        description="Who was paid, or who paid. It can be changed, never removed.",
    )
    installments: int | None = Field(
        None,
        ge=1,
        le=MOST,
        description="Into how many the purchase is divided; 1 = it is not. The whole purchase is "
        "divided again.",
    )
    notes: str | None = Field(
        None, max_length=500, description='Replaces the notes of the entry; "" removes them.'
    )
    receipt: int | None = None
    whole: bool | None = Field(
        None,
        description="Only for a purchase in installments: true = correct the whole purchase, also "
        "when only its amount or its date was said; false = only the installment with this number.",
    )
    amount_is: Literal["total", "each"] | None = Field(
        None,
        description="Only with whole: what `amount` is, as it was said: of the whole purchase "
        "(also when empty) or of each installment.",
    )
    months_over: bool = Field(
        False,
        description="true only after the person agreed to change months that are over, which this "
        "tool asks for when it is needed.",
    )


class RestoreTransaction(_Args):
    """Restores a deleted entry, with the installments that were deleted together with it."""

    transaction_id: int


class OfferExclusion(_Args):
    """Shows an entry in the chat with an "Excluir" button, when the person asked to delete it. \
It deletes nothing: only a person can, by pressing the button and confirming. One call for each \
entry."""

    transaction_id: int
    whole: bool = Field(
        False,
        description="true when they want a whole purchase in installments gone. Otherwise the "
        "button lets them choose between that installment and the purchase.",
    )


class FindTransactions(_Args):
    """Looks up entries (most recent first) to check or correct. A purchase in installments is \
listed once, by the installment of now: for the one of another month, give the dates of that month. \
For sums and reports use get_figures or query_ledger."""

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


def _period(value: Any) -> Any:
    try:
        return value if isinstance(value, Period) else Period.parse(str(value))
    except ValueError as exc:
        raise ValueError(
            'a period looks like "2026-03", "2026", "week:2026-03-18", "2026-03-18" or '
            '"2026-03-01..2026-03-15"'
        ) from exc


class GetFigures(_Args):
    """What was spent, what came in and what is left in a period, with the spending by category, \
by person and by payment method, and month by month when the period is of several whole months. For \
one month, `cotas` are the limits the household set for some categories, with what is left of each. \
These are the figures the app itself shows, so an answer about any of them comes from here. Call \
it once for each period to compare. Transfers and deleted entries are in none of them."""

    period: Annotated[Period, BeforeValidator(_period), WithJsonSchema({"type": "string"})] = Field(
        description='The month "2026-03", the year "2026", the week (Sunday to Saturday) with a '
        'given day in it "week:2026-03-18", one day "2026-03-18", or from one day to another, '
        'both included, "2026-03-01..2026-03-15".'
    )
    category: str | None = Field(None, description="Only this category, as it is listed.")
    person: str | None = Field(None, description="Only what this person paid or received.")
    method: Method | None = Field(None, description="Only this payment method.")


class QueryLedger(_Args):
    __doc__ = (
        "Runs ONE read-only SQL query (SELECT) on the ledger and returns up to 200 rows: for what "
        "get_figures does not give, such as one counterparty, a word, the largest expenses, days "
        "of the week or averages.\n\n" + LEDGER_SCHEMA
    )

    sql: str = Field(description="A single SELECT (or WITH ... SELECT) in SQLite SQL.")


class EntrySoFar(_Divided):
    """What is already known of an entry that cannot be recorded yet. Leave out what is not \
known."""

    kind: Kind | None = None
    amount: Amount | None = None
    description: str | None = Field(
        None, max_length=200, description="What it was, short, in Portuguese, when that was said."
    )
    date: dt.date | None = Field(
        None, description="The day it happened, YYYY-MM-DD, only when it is not the message's."
    )
    time: dt.time | None = Field(None, description="HH:MM (24h), only when it was said.")
    person: str | None = Field(
        None, description="Who paid or received, only when it is not whoever sent the message."
    )
    counterparty: str | None = Field(
        None, max_length=MAX_COUNTERPARTY, description="Who was paid, or who paid."
    )
    category: str | None = Field(None, max_length=MAX_CATEGORY)
    method: Method | None = None


class AskQuestion(_Args):
    """Asks a question, which anyone of the household may answer, and keeps this conversation open \
for the answer. It is the only way to wait for an answer: without it the conversation closes when \
your turn ends. At most one question per turn, but for a message with several entries that cannot \
be recorded yet: then one for each of them, all in the same turn. If it is the only thing you do in a turn (nothing recorded, changed or \
found in the ledger), calling it ends the turn at once and the question is the only message \
the person gets: put in it everything they need to answer."""

    question: str = Field(min_length=1, max_length=500, description="In Portuguese.")
    options: list[Annotated[str, Field(min_length=1, max_length=40)]] = Field(
        default_factory=list,
        max_length=8,
        description="Possible answers, in Portuguese; they become buttons. The app adds a button "
        "for any other answer by itself.",
    )
    new_category: str | None = Field(
        None,
        min_length=1,
        max_length=MAX_CATEGORY,
        description="When no category of the list fits: a short name for a new one, in Portuguese. "
        "The system adds the button that creates it after your options, which are the closest "
        "categories of the list.",
    )
    transaction_id: int | None = Field(
        None, description="The recorded entry the question is about."
    )
    entry: EntrySoFar | None = Field(
        None,
        description="Whenever the question is about an entry you cannot record yet (who was "
        "paid, what it was for or the amount is missing): what you already know of it. It "
        "becomes a pending entry, which waits for as long as it takes.",
    )
    pending: Pending | None = Field(
        None,
        description="The number of the pending entry the question is about (3 for P3), to ask "
        "again about it. Pass in entry only what the person corrected of it.",
    )


class DiscardPending(_Args):
    """Gives up a pending entry, when a person says to leave it, that it did not happen, or that it \
is one the ledger already has. Nothing of it was recorded, so nothing is deleted."""

    pending: Pending = Field(description="Its number (3 for P3).")


class SendReceipt(_Args):
    """Shows again, in the conversation, the receipt (photo or PDF) of an entry."""

    transaction_id: int


class SetLinesAside(_Args):
    """Accounts for lines of the document that lead to no new entry. Call it once per reason, \
with all the lines it applies to."""

    lines: Lines = Field(description='The numbers of the lines, such as "1-6, 9".')
    reason: Literal["not_an_entry", "already_recorded", "needs_person"] = Field(
        description="not_an_entry = a heading, a total, a balance, an address: no purchase, "
        "payment, refund or income of its own. already_recorded = the ledger already has it: pass its "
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
    new_name: str = Field(min_length=1, max_length=MAX_CATEGORY)
    description: str | None = Field(None, max_length=MAX_CATEGORY_DESCRIPTION)


class OfferMerge(_Args):
    """Shows in the chat the button that merges two categories, when a person asked for it: all the \
entries of one go to the other, and it leaves the list. It merges nothing: only a person can, by \
pressing the button and confirming."""

    category: str = Field(description="The one that leaves the list.")
    into: str = Field(description="The one that stays, with the entries of both.")


class OfferFixo(_Args):
    """Shows in the chat the button that creates, changes or ends a fixo. It does nothing by itself: only a \
person can, by pressing it."""

    what: Literal["create", "change", "end"]
    fixo: FixoNumber | None = Field(None, description="Which one to change or end (2 for F2).")
    name: str | None = Field(
        None,
        min_length=1,
        max_length=MAX_COUNTERPARTY,
        description='Short, in Portuguese: "Aluguel", "Luz".',
    )
    kind: Literal["expense", "income"] | None = None
    amount: Amount | None = None
    varies: bool | None = Field(
        None, description="true when every month it is another amount, such as electricity: "
        "`amount` is then about how much it is."
    )  # fmt: skip
    counterparty: str | None = Field(
        None, min_length=1, max_length=MAX_COUNTERPARTY, description="Who is paid, or who pays."
    )
    category: str | None = Field(None, min_length=1, max_length=MAX_CATEGORY)
    day: int | None = Field(None, ge=1, le=31, description="Of the month.")
    from_month: str | None = Field(
        None,
        pattern=r"^2[01]\d\d-(0[1-9]|1[0-2])$",
        description="From which month on, YYYY-MM, when they say. To end one, the first month without it.",
    )


class DismissPrevisto(_Args):
    """Says that a previsto did not happen in its month. The fixo goes on."""

    previsto: PrevistoKey = Field(description='"F2 2026-12".')


class Remember(_Args):
    """Stores in memory a lasting fact or preference that a person asked you to remember, or gave \
as lasting in answer to a question of yours."""

    text: str = Field(min_length=1, max_length=300, description="In Portuguese.")


class StayQuiet(_Args):
    """Leaves the new message alone: no reply, nothing recorded, and nobody sees that you read it. \
Call it, and nothing else, when the message is people talking to each other and there is nothing \
to record or to ask about it. Refused when they called you."""


@dataclass
class RunState:
    """What one agent run is working on and what it has produced so far."""

    thread_id: int
    user: User  # who the run is for
    # When the message being answered was sent, in the household's time zone. It is the input
    # timestamp of every entry this run records, and their default for when they happened.
    input_at: dt.datetime
    outbox: list[OutItem] = field(default_factory=list)
    # What was saved, in order (pt-BR): said as lines when the run fails; the changes that are
    # not to an entry are said in a notice in any case, so that everyone knows of them.
    changes: list[Change] = field(default_factory=list)
    # The entries this run recorded, changed or restored, by number, each as it is now and with
    # what was done to it ("done"). They are shown under the reply, whatever the model writes:
    # nothing is written to the ledger without people being shown it.
    entries: dict[int, dict[str, Any]] = field(default_factory=dict)
    # A lookup (find_transactions, get_figures, query_ledger) returned something: the run may have an answer
    # to give, whatever else it does.
    found: bool = False
    # The document this run works through a part of; None in an ordinary run.
    document: int | None = None
    # A question was asked before anything was recorded or changed, and not about an existing
    # entry: nothing is recorded in the rest of the run.
    asked_first: bool = False
    # They called nheww by its name or replied to it: the message gets an answer, whatever it is.
    called: bool = True
    quiet: bool = False  # the run left the message alone (StayQuiet)
    # What an earlier attempt at this message recorded before the program stopped. Each of them
    # stands for one entry that this run would record again.
    before: list[dict[str, Any]] = field(default_factory=list)
    message_id: int | None = None  # the message being answered: what settles a pending entry
    # The pending entries this message may settle (pending.py), and the one it certainly is
    # about: a tap on its question, or a reply to it.
    answerable: set[int] = field(default_factory=set)
    target: int | None = None
    discarded: list[int] = field(default_factory=list)  # pending entries this run gave up
    # What could not be saved because the ledger has an equal entry, by the number of that one,
    # with the pending entry it is, if any: a question about it makes it wait.
    refused: dict[int, tuple[dict[str, Any], int | None]] = field(default_factory=dict)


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
    "restore_transaction": RestoreTransaction,
    "offer_exclusion": OfferExclusion,
    "find_transactions": FindTransactions,
    "get_figures": GetFigures,
    "query_ledger": QueryLedger,
    "ask_question": AskQuestion,
    "discard_pending": DiscardPending,
    "send_receipt": SendReceipt,
    "set_lines_aside": SetLinesAside,
    "rename_category": RenameCategory,
    "offer_merge": OfferMerge,
    "offer_fixo": OfferFixo,
    "dismiss_previsto": DismissPrevisto,
    "remember": Remember,
    "stay_quiet": StayQuiet,
}

# What a run on a part of a document can do. It answers nobody and asks nobody: that is for the
# ordinary run that follows the last part, which has every tool but set_lines_aside.
_DOCUMENT_TOOLS = ("record_transaction", "set_lines_aside", "find_transactions", "query_ledger")

# More than these are not offered for exclusion at once: a wall of buttons is pressed unread.
MAX_OFFERS = 5

# How the button that creates a category is written, after the options of the question.
CREATE = "Criar a categoria {}"

# Said to the model with every entry it saves, at the moment it is about to write its reply.
SHOWN = (
    "The system shows this entry in the chat as a line of its own, with who was paid or who paid, "
    "the amount, the date, the category, the payment method and the number. That line is the "
    'confirmation. Unless the new message calls or answers you, reply with "-", or with a remark on what the '
    "line cannot say and nothing else. Never write those values."
)
# With one that was pending until now.
SETTLED = (
    "The line of the pending entry shows it as recorded now, in the place where it waited, with "
    'all its values. If the new message is a tap, reply with "-". Otherwise say in one short '
    "sentence what you recorded, without those values."
)
# And with one it corrects: what changed is what the person wants to read.
CORRECTED = (
    "The system shows this entry in the chat, under your reply, as it is now. Say what changed, "
    "with the new value, and nothing else that the entry has."
)

# Said when an equal entry was found and nothing was saved. In a run on a part of a document
# there is nobody to ask.
REPEATED = (
    "Nothing was saved, so do not say that it was. If this may be one more like the candidate, "
    "ask now, with ask_question and the candidate's transaction_id, whether it is another one or "
    "the same. Only if it clearly is something else that cost the same, or the person said that "
    "it is another one, call again with allow_duplicate=true."
)
REPEATED_IN_DOCUMENT = (
    "Nothing was saved. If it is the same purchase, use set_lines_aside with already_recorded; if "
    "it clearly is another one, call again with allow_duplicate=true."
)


# Said when it may be what was expected of a fixo, and may not.
PERHAPS = (
    "Nothing was saved, so do not say that it was. Ask with ask_question whether this is that previsto, "
    'with what is different in the question ("O aluguel previsto era de R$ 2.400,00. É esse que você '
    'pagou, Ana?") and what you know of the entry in `entry`. When they answer, call again with '
    "`previsto`. Only if the message already says that it is something else, call again with previsto=0."
)
PERHAPS_IN_DOCUMENT = (
    "Nothing was saved. If it clearly is something else, call again with previsto=0. Otherwise use "
    "set_lines_aside with needs_person, and say in the note which previsto it may be."
)
EXPECTED = (
    "It is what was expected, and the system says so in the chat, where its line shows it as recorded. "
    'Unless the new message calls or answers you, reply with "-".'
)

WHICH_PARCELAS = (
    "Nothing was changed: this is one installment of a purchase that has others. Pass whole=true to "
    "correct the purchase, or whole=false for this installment alone. What is true of the purchase "
    "(its shop, its price, how it was paid) is of the whole. When what they said does not tell, ask "
    'with ask_question ("Só esta parcela", "A compra toda").'
)
MONTHS_OVER = (
    "Nothing was changed yet. The purchase has installments in months that are over ({months}), and "
    "the figures of those months would change too. Tell the person so and ask with ask_question "
    "whether to go on. If they agree, call again with months_over=true."
)
# What a correction can change that moves a figure of a month.
_IN_FIGURES = {"kind", "amount", "each", "category", "method", "user_id", "installments"}


def _divide(said: dict[str, Any], day: dt.date) -> Plan | None:
    """The parcelas of what was said of an entry (the fields of _Divided and its amount), the first
    of them on `day` unless the day of the purchase was said. None when it is not in parcelas."""
    if (said.get("installments") or 1) < 2:
        if said.get("installment") or said.get("installments_left"):
            raise StoreError("Say in `installments` into how many the purchase was divided.")
        return None
    if said.get("kind") not in (None, "expense"):
        raise StoreError("Only an expense is divided into installments.")
    try:
        return plan(
            int(parse_amount(said["amount"]) * 100),
            said["installments"],
            amount_is=said.get("amount_is"),
            which=said.get("installment"),
            left=said.get("installments_left"),
            day=day,
            bought_on=said.get("purchase_date"),
        )
    except ValueError as exc:
        raise StoreError(f"Nothing was saved: {exc}.") from exc


def _as_total(said: dict[str, Any], day: dt.date) -> dict[str, Any]:
    """What is known of an entry, with the amount that will be recorded: of all the parcelas."""
    divided = _divide(said, day) if said.get("amount") is not None else None
    if divided is None:
        return said
    amounts = [one.cents for one in divided.parcelas]
    return said | {
        "amount": Decimal(divided.total) / 100,
        "amount_is": "left" if said.get("installments_left") else None,
        "each": _reais(amounts[-1]) if len(amounts) > 1 else None,
        "purchase_date": None,
        "date": divided.parcelas[0].day,
    }


def _reais(cents: int) -> str:
    """-50005 -> "-500.05"."""
    return f"{'-' if cents < 0 else ''}{abs(cents) // 100}.{abs(cents) % 100:02d}"


def _three(figures: Figures | Month) -> dict[str, str]:
    return {
        "income": _reais(figures.income),
        "spending": _reais(figures.spending),
        "left": _reais(figures.left),
    }


def describe_entry(tx: dict) -> str:
    """One entry in plain words (pt-BR): what, with whom, how much, how, in which category.
    The counterparty is named unless the description already does: "Almoço (Sabor Mineiro)",
    but "Almoço no Sabor Mineiro" and "Uber" as they are."""
    what, who = tx["description"], tx.get("counterparty")
    if who and normalize(who) not in normalize(what):
        what = f"{what} ({who})"
    parts = [amount_shown(tx)]
    if tx["method"] in METHOD_NAMES:
        parts.append(METHOD_NAMES[tx["method"]])
    if parcelas := parcelas_shown(tx):
        parts.append(parcelas)
    if tx["category"]:
        parts.append(tx["category"])
    return f"{what} — {', '.join(parts)}"


def _candidate(one: Previsto) -> dict[str, Any]:
    return {
        "previsto": f"F{one.fixo} {one.month}",
        "name": one.name,
        "counterparty": one.counterparty,
        "amount": _reais(one.cents),
        "amount_is": "an estimate" if one.estimate else "exact",
        "date": str(one.day),
    }


def entry_change(done: str, tx: dict) -> Change:
    """What was done to an entry ("registrado", "atualizado", "restaurado"), with
    the entry as it was left."""
    return Change(f"Lançamento #{tx['id']} {done}: {describe_entry(tx)}", tx, done)


class Toolbox:
    def __init__(self, store: Store, settings: Settings, run: RunState, users: list[User]) -> None:
        self.store = store
        self.settings = settings
        self.run = run
        self.users = users
        self.money, self.cotas = Money(store), Cotas(store)
        self.calls = 0

    @property
    def only_asked(self) -> bool:
        """True when questions are all the run has to show for itself: nothing recorded or
        changed, nothing found in the ledger that it might be about to report, and nothing else
        to send. The run stops there and the question is the whole message. Left to go on, the
        model says the question a second time as a sentence of its own, or goes on to record
        the entry it has just asked about with an answer nobody gave."""
        return (
            not self.run.changes
            and not self.run.found
            and bool(self.run.outbox)
            and all(isinstance(item, OutQuestion) for item in self.run.outbox)
        )

    @property
    def saved(self) -> bool:
        """Did the run do anything that its reply may say was done? A question does nothing, and
        neither does an offer to exclude or to merge: people do that themselves."""
        return bool(self.run.changes) or any(isinstance(item, OutFile) for item in self.run.outbox)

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

    async def _receipt(
        self, attachment_id: int | None, pending: dict[str, Any] | None = None
    ) -> int | None:
        if attachment_id is None:
            return None
        attachment = await self.store.get_attachment(attachment_id)
        threads = {self.run.thread_id, pending["thread_id"] if pending else None}
        if attachment is None or attachment["thread_id"] not in threads:
            raise StoreError(f"Attachment #{attachment_id} does not belong to this conversation.")
        if attachment["erased_at"]:
            raise StoreError(f"Attachment #{attachment_id} was erased with its entry.")
        return attachment_id

    def _when(
        self, day: dt.date | None, time: dt.time | None, base: dt.datetime | None = None
    ) -> dt.datetime:
        """When an entry happened: what is known, completed with the moment of the input (`base`).

        Nothing known gives exactly the input timestamp; a day without a time gives that day
        at the input's time of day; a time without a day gives that time on the input's day.
        """
        base = base or self.run.input_at
        if day is None and time is None:
            return base
        clock = time.replace(tzinfo=None) if time is not None else base.time()
        return dt.datetime.combine(day or base.date(), clock, tzinfo=base.tzinfo)

    async def _pending(self, number: int) -> dict[str, Any]:
        """The pending entry of a number the model gave, if the new message can be about it."""
        pending = await self.store.pending_entry(number)
        if pending is None:
            raise StoreError(f"There is no pending entry P{number}.")
        if pending["status"] != "open" and pending["settled_from"] != self.run.message_id:
            what = "discarded it" if pending["status"] == "discarded" else "answered first"
            raise StoreError(
                f"P{number} does not wait any more: {pending['settled_by']} {what}. Nothing was "
                "saved. Tell the person so."
            )
        if number not in self.run.answerable:
            raise StoreError(
                f"Nothing was done: the new message does not say that it is about P{number}. If it "
                "may be, ask with ask_question which entry they mean, with the entries as options "
                '("Ronalda, R$ 150,00"). If it is not for you, stay out of it.'
            )
        return pending

    async def _pending_meant(
        self, a: RecordTransaction, known: dict[str, Any]
    ) -> dict[str, Any] | None:
        """The pending entry that is being recorded. When the model does not say, it is the one
        this conversation is about, if everything known of it fits. When something else fits too,
        or that one does not, the model has to say."""
        if self.run.document is not None or a.pending == 0:
            return None
        if a.pending is not None:
            return await self._pending(a.pending)
        waiting = await self.store.pending_entries()
        near = [one for one in waiting if one["id"] in self.run.answerable]
        before = {entry["id"] for entry in self.run.before}
        for one in await self.store.pending_settled_from(self.run.message_id):
            if one["transaction_id"] in before and alike(one["draft"], known):
                return one
        day = a.date or self.run.input_at.date()
        like = [
            one
            for one in waiting
            if alike(one["draft"], known)
            and (one in near or abs(dt.date.fromisoformat(one["draft"]["date"]) - day).days <= 1)
        ]
        here = [one for one in near if one["thread_id"] == self.run.thread_id]
        if len(like) == 1 and like[0] in here and self.run.target in (None, like[0]["id"]):
            return like[0]
        doubt = like or [one for one in here if one["id"] == self.run.target]
        if doubt:
            which = ", ".join(f"P{one['id']}" for one in doubt)
            raise StoreError(
                f"Nothing was saved yet. Is this the pending entry {which}? Call again with its "
                "number in `pending`, or with pending=0 if it is another entry."
            )
        return None

    def _category(self, name: str) -> str:
        """The name of the category on the list that the model means, or of a new one that a person
        chose: nheww itself adds none."""
        if found := self.store.find_category(name):
            return found["name"]
        if self.run.document is None and self.store.may_create_category(
            name, self.run.thread_id, self.run.answerable, self.run.message_id
        ):
            return " ".join(name.split())
        there = f"Nothing was saved: {name!r} is not on the list of categories. {self._known()} "
        if self.run.document is not None:
            raise StoreError(
                f"{there}If the description of one takes this in, use it. If none does, use "
                "set_lines_aside with needs_person and say in the note what it is."
            )
        raise StoreError(
            f"{there}If the description of one takes this in, use it. If none does, ask with "
            "ask_question: the closest ones as options, and a short name for a new one in "
            "new_category."
        )

    def _known(self) -> str:
        return "The categories: " + ", ".join(c["name"] for c in self.store.categories()) + "."

    def _new_category(self, name: str) -> None:
        """The program tells everyone, in a notice: the list is the whole casa's."""
        self.run.changes.append(Change(f"Categoria {name} criada"))

    def _log_change(self, done: str, tx: dict) -> None:
        self.run.changes.append(entry_change(done, tx))
        # An entry recorded and then corrected in the same run is, to the person, recorded.
        first = self.run.entries.get(tx["id"], {}).get("done", done)
        self.run.entries[tx["id"]] = tx | {"done": first}

    # --- handlers --------------------------------------------------------------------------------

    async def _record_transaction(self, a: RecordTransaction) -> dict:
        said = a.model_dump(include={"kind", "amount", *_SAID_OF_PARCELAS})
        total = _as_total(said, self.run.input_at.date())["amount"]
        known = {"kind": a.kind, "amount": total, "counterparty": a.counterparty}
        asked = [item.entry for item in self.run.outbox if isinstance(item, OutQuestion)]
        if self.run.asked_first and any(entry is None or alike(entry, known) for entry in asked):
            # The run began by asking about something that is not recorded: as a rule, what
            # this entry still lacks. The model has gone on to record such an entry in the
            # same run, with a name out of its own instructions.
            raise StoreError(
                "You have just asked the person about something that is not recorded yet. "
                "Nothing is recorded on a guess: end your turn now, and record when the answer "
                "arrives."
            )
        pending = await self._pending_meant(a, known)
        if pending is not None and pending["status"] == "recorded":
            entry = await self.store.as_recorded(pending["transaction_id"])
            self.run.before = [one for one in self.run.before if one["id"] != entry["id"]]
            self._log_change("registrado", entry)
            return {"ok": True, "transaction": entry, "status": "You had already recorded this one, before you were interrupted.", "shown": SETTLED}  # fmt: skip
        draft = pending["draft"] if pending else {}
        if a.installments in (None, draft.get("installments")):
            for name in _SAID_OF_PARCELAS:
                if said[name] is None and (
                    name != "amount_is" or parse_amount(draft.get("amount") or 1) == a.amount
                ):
                    said[name] = draft.get(name)
        person = self._person(a.person or draft.get("person") or (pending or {}).get("person"))
        if self.run.document is not None and not a.lines:
            raise StoreError(
                "Say in `lines` which lines of the document this entry is written on. Only what "
                "is in the document is recorded now."
            )
        receipt = self.run.document or await self._receipt(a.receipt, pending)
        if receipt is None and pending is not None:
            # The model does not see the files of another conversation, where it may have waited.
            receipt = await self.store.receipt_of_pending(pending["id"])
        if a.lines and receipt is None:
            raise StoreError("Pass in `receipt` the attachment those lines belong to.")
        chosen = a.category or draft.get("category")
        if chosen is None and a.kind in IN_CATEGORIES:
            raise StoreError(
                f"Nothing was saved: this {a.kind} needs its category. {self._known()} If you cannot "
                "tell which it is, ask."
            )
        chosen = self._category(chosen) if chosen else None
        when, input_at = self._when(a.date, a.time), self.run.input_at
        if pending is not None:
            # It happened when it was told, however much later the missing detail came.
            input_at = pending["told_at"].astimezone(self.settings.tz)
            day = a.date or dt.date.fromisoformat(draft["date"])
            hour = a.time or (dt.time.fromisoformat(draft["time"]) if draft.get("time") else None)
            when = self._when(day, hour, input_at)
        if said["purchase_date"] and not said["installments"]:
            raise StoreError("purchase_date goes with installments. For any other entry use date.")
        divided, amount = _divide(said, when.date()), a.amount
        if divided is not None:
            when = dt.datetime.combine(divided.parcelas[0].day, when.timetz())
            amount = Decimal(divided.total) / 100
        for entry in self.run.before if pending is None else ():
            if (entry["kind"], Decimal(entry["amount"]), entry["date"]) == (
                a.kind, amount, f"{when:%Y-%m-%d}",
            ):  # fmt: skip
                self.run.before.remove(entry)
                self._log_change("registrado", entry)
                return {
                    "ok": True,
                    "transaction": entry,
                    "status": "You had already recorded this one, before you were interrupted.",
                    "shown": SHOWN,
                }
        # Checking for an equal entry and saving are one step: runs of different people happen
        # at the same time, and two of them may be reporting the same purchase.
        async with self.store.recording:
            expected = self._expected(a, amount, chosen, when.date(), divided)
            settles = expected.surely
            if expected.perhaps:
                return {
                    "ok": False,
                    "status": "possible_previsto",
                    "candidates": [_candidate(one) for one in expected.perhaps],
                    "hint": PERHAPS if self.run.document is None else PERHAPS_IN_DOCUMENT,
                }
            if not a.allow_duplicate:
                candidates = await self.store.find_duplicates(
                    a.kind, amount, when.date(), receipt if a.lines else None, divided
                ) or self.store.entries(expected.recorded)
                if candidates:
                    held = a.model_dump(include=set(EntrySoFar.model_fields)) | said
                    held = _as_total(held, when.date())
                    held |= {"date": when.date(), "currency": self.settings.currency}
                    held["person"] = person.name
                    for one in candidates:
                        self.run.refused[one["id"]] = held, pending["id"] if pending else None
                    return {
                        "ok": False,
                        "status": "possible_duplicate",
                        "candidates": candidates,
                        "hint": REPEATED if self.run.document is None else REPEATED_IN_DOCUMENT,
                    }
            category_id, category, created = (
                await self.store.resolve_category(chosen, a.category_description)
                if chosen
                else (None, None, False)
            )
            if created:
                self._new_category(category)
            with self.store.db.transaction():
                tx = await self.store.insert_transaction(
                    kind=a.kind,
                    amount=amount,
                    currency=self.settings.currency,
                    occurred_at=when,
                    plan=divided,
                    input_at=input_at,
                    description=a.description,
                    counterparty=a.counterparty,
                    method=a.method,
                    user_id=person.id,
                    category_id=category_id,
                    notes=a.notes,
                    thread_id=self.run.thread_id,
                    attachment_id=receipt,
                    document_lines=a.lines,
                    created_by=pending["told_by"] if pending else self.run.user.id,
                    pending=pending["id"] if pending else None,
                    settled_by=self.run.user.id,
                    settled_from=self.run.message_id,
                )
                if settles is not None:
                    settle(self.store, settles, tx["id"], self.run.user.id)
        if self.run.document is not None:
            # Hundreds of these may follow one another: the answer is as short as it can be.
            return {"ok": True, "entry": tx["id"], "category": category}
        self._log_change("registrado", tx)
        return {
            "ok": True,
            "transaction": tx,
            "category": category,
            **(
                {"category_created": "The system tells everyone of it, so your reply does not."}
                if created
                else {}
            ),
            "shown": SETTLED if pending else EXPECTED if settles else SHOWN,
        }

    def _expected(
        self,
        a: RecordTransaction,
        amount: Decimal,
        category: str | None,
        day: dt.date,
        divided: Plan | None,
    ) -> Match:
        """What the entry has to do with the previstos. That it is one of which it is not certain, a
        person says: the model's word counts once a question was answered in this conversation."""
        if divided is not None or a.kind not in ("expense", "income"):
            return Match()
        found = match(
            self.store,
            kind=a.kind,
            cents=int(amount * 100),
            counterparty=a.counterparty,
            category=category,
            description=a.description,
            day=day,
        )
        if a.previsto is None:
            return found
        if a.previsto == NO_PREVISTO:
            return Match(recorded=found.recorded)
        one = previstos.one(self.store.db, *a.previsto)
        if one is None or one.status != "waiting" or one.kind != a.kind:
            raise StoreError(
                "Nothing was saved: that previsto does not wait. Leave `previsto` empty and call again."
            )
        if found.surely != one and not self.store.db.value(
            "SELECT 1 FROM questions WHERE thread_id = ?1 AND answered_in IS NOT NULL",
            self.run.thread_id,
        ):
            return Match(perhaps=[one])
        return Match(surely=one)

    async def _update_transaction(self, a: UpdateTransaction) -> dict:
        self.store.refuse_deleted(a.transaction_id)  # whatever else is wrong with the call
        given = {k: getattr(a, k) for k in a.model_fields_set if getattr(a, k) is not None}
        for name in ("transaction_id", "whole", "amount_is", "months_over"):
            given.pop(name, None)
        if not given.keys() - {"category_description"}:
            raise StoreError("No field to change was given.")
        entry = await self.store.get_transaction(a.transaction_id)
        if entry is None:
            raise StoreError(f"Entry #{a.transaction_id} does not exist.")
        several = (await self.store.marks([a.transaction_id]))[a.transaction_id]["parcelas"] > 1
        divides = (a.installments or 1) != (entry["installments"] or 1)
        whole = True if a.installments and divides else a.whole
        if given.get("installments") and not divides:
            given.pop("installments")
        day, time = given.pop("date", None), given.pop("time", None)
        changes: dict[str, Any] = {}
        created = False
        for key, value in given.items():
            if key == "person":
                changes["user_id"] = self._person(value).id
            elif key == "receipt":
                changes["attachment_id"] = await self._receipt(value)
            elif key == "category":
                changes[key] = self._category(value)
                created = self.store.find_category(value) is None
            elif key == "notes":
                changes[key] = value or None  # an empty string removes them
            else:
                changes[key] = value
        if not changes.keys() - {"category_description"} and day is None and time is None:
            raise StoreError("No field to change was given.")
        if a.kind in IN_CATEGORIES and "category" not in changes and entry["category"] is None:
            raise StoreError(f"This {a.kind} needs its category: give it too. {self._known()}")
        if several and whole is None:
            raise StoreError(WHICH_PARCELAS)
        whole = bool(whole)
        if whole and a.amount_is == "each" and "amount" in changes:
            changes["each"] = changes.pop("amount")
        if whole and not a.months_over and (day is not None or changes.keys() & _IN_FIGURES):
            count = changes.get("installments", 0)
            over = await self.store.months_over(
                a.transaction_id, day=day, installments=count, each=changes.get("each")
            )
            if over and (several or count):
                raise StoreError(MONTHS_OVER.format(months=", ".join(over)))
        tx = await self.store.update_transaction(
            a.transaction_id,
            changes,
            day=day,
            time=time.replace(tzinfo=None) if time is not None else None,
            by=self.run.user.id,
            thread_id=self.run.thread_id,
            whole=whole,
        )
        assert tx is not None  # noqa: S101 - it was there just before
        if created:
            self._new_category(tx["category"])
        self._log_change("atualizado", tx)
        return {"ok": True, "transaction": tx, "shown": CORRECTED}

    async def _restore_transaction(self, a: RestoreTransaction) -> dict:
        tx = await self.store.restore_transaction(
            a.transaction_id, by=self.run.user.id, thread_id=self.run.thread_id
        )
        if tx is None:
            raise StoreError(f"Entry #{a.transaction_id} does not exist.")
        self._log_change("restaurado", tx)
        return {"ok": True, "transaction": tx, "shown": SHOWN}

    async def _offer_exclusion(self, a: OfferExclusion) -> dict:
        tx = await self.store.get_transaction(a.transaction_id)
        if tx is None:
            raise StoreError(f"Entry #{a.transaction_id} does not exist.")
        if tx["status"] == "void":
            raise StoreError(f"Entry #{a.transaction_id} is already excluded: say so.")
        several = (await self.store.marks([a.transaction_id]))[a.transaction_id]["parcelas"] > 1
        offer = OutExclusion(
            a.transaction_id, None if a.whole or not several else tx["installment"]
        )
        offers = [item for item in self.run.outbox if isinstance(item, OutExclusion)]
        if offer not in offers:
            if len(offers) == MAX_OFFERS:
                raise StoreError(
                    f"At most {MAX_OFFERS} entries are offered at once. Say that the others were "
                    "left out."
                )
            self.run.outbox.append(offer)
        return {
            "ok": True,
            "status": "Nothing was deleted. The entry will be shown under your reply with the "
            "button. Say in one short sentence that they can confirm there, without repeating "
            "what the entry has.",
        }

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

    async def _get_figures(self, a: GetFigures) -> dict:
        period, today = a.period, self.store.db.today()
        only: dict[str, Any] = {}
        if a.category:
            category = self.store.find_category(a.category)
            if category is None:
                raise StoreError(f"There is no category {a.category!r}. {self._known()}")
            only["category"] = category["id"]
        if a.person:
            only["person"] = self._person(a.person).id
        if a.method:
            only["method"] = a.method
        figures = self.money.figures(period, **only)
        self.run.found = self.run.found or figures.entries > 0 or figures.coming > 0

        def shares(parts: list[Part]) -> list[list[str]]:
            return [
                [part.key if part.by == "method" else part.name or "(none)", _reais(part.spending)]
                for part in parts
            ]

        state = period.state(today)
        told = {
            "first": str(period.first),
            "last": str(period.last),
            "state": state,
            "entries": figures.entries,
            **_three(figures),
            "spending_by_category": shares(figures.categories),
            "spending_by_person": shares(figures.people),
            "spending_by_method": shares(figures.methods),
        }
        if kept := self.cotas.of(period):
            told["cotas"] = [
                {
                    "categories": list(one.terms.names),
                    "limit": _reais(one.limit),
                    "spent": _reais(one.spent),
                    **(
                        {"left": _reais(one.left)}
                        if one.left >= 0
                        else {"over_by": _reais(-one.left)}
                    ),
                }
                for one in kept.cotas
                if "category" not in only or only["category"] in one.terms.categories
            ]
            self.run.found = self.run.found or bool(told["cotas"])
        if state == "running":
            told["note"] = (
                f"This period is not over: today is {today}. Do not compare it with a whole one; "
                "compare the same days of each."
            )
        if state == "coming":
            told["note"] = (
                "This period has not begun: none of it was spent or received yet. It is what the "
                "ledger already holds for it, such as the installments that fall in it."
            )
        if figures.coming:
            told["coming"] = _reais(figures.coming)
            told["note"] = (
                f"{told.get('note', '')} `coming` is what the ledger already holds for the months "
                "after this one, such as installments: it is not spent yet and is in no other figure."
            ).strip()
        parts = [*figures.categories, *figures.people, *figures.methods]
        if any(one.spending < 0 for one in (figures, *parts)):
            told["note"] = (
                f"{told.get('note', '')} A spending below zero means that shops gave back more in "
                "refunds than was spent. Say that in words, without the minus sign."
            ).strip()
        whole = Period.month(period.first).first == period.first
        whole = whole and Period.month(period.last).last == period.last
        months = self.money.months(period.first, period.last, **only) if whole else []
        if len(months) > 1:
            told["by_month"] = [
                {"month": month.period.text, **_three(month)}
                | ({"state": "coming"} if month.period.state(today) == "coming" else {})
                for month in months
                if month.period.state(today) != "coming" or month.income or month.spending
            ]
        if a.category or a.method:
            # Nothing comes in through a category of expenses: this would only mislead.
            for one in (told, *told.get("by_month", ())):
                del one["left"]
        return {"ok": True, **told}

    async def _query_ledger(self, a: QueryLedger) -> dict:
        result = await self.store.db.query_readonly(a.sql)
        self.run.found = self.run.found or bool(result["rows"])
        return {"ok": True, **result}

    async def _ask_question(self, a: AskQuestion) -> dict:
        if (
            a.transaction_id is not None
            and await self.store.get_transaction(a.transaction_id) is None
        ):
            raise StoreError(f"Entry #{a.transaction_id} does not exist.")
        options = list(a.options)
        if a.new_category is not None:
            if there := self.store.find_category(a.new_category):
                raise StoreError(
                    f"{there['name']!r} is on the list already: if it may fit, it is one of the "
                    "options, and new_category is for a name that is not there."
                )
            options.append(CREATE.format(" ".join(a.new_category.split())))
        entry, pending = await self._held_up(a)
        others = [item for item in self.run.outbox if isinstance(item, OutQuestion)]
        if others and (
            entry is None
            or any(item.entry is None or (pending and item.pending == pending) for item in others)
        ):
            raise StoreError(
                "A question is already queued in this turn. Ask one at a time and wait for the "
                "answer."
            )
        self.run.outbox.append(
            OutQuestion(a.question, options, a.transaction_id, entry, pending, a.new_category)
        )
        self.run.asked_first = not self.run.changes and a.transaction_id is None
        return {
            "ok": True,
            "status": "The question will be written as a message of its own, after your reply, and "
            "this conversation stays open for the answer. End your turn now: the reply confirms "
            "what you recorded or changed, or answers what was asked, and does not announce, "
            "explain or repeat the question. Record nothing about what you asked until the "
            "answer arrives.",
        }

    async def _held_up(self, a: AskQuestion) -> tuple[dict[str, Any] | None, int | None]:
        """What is known of the entry a question holds up, and its number if it is pending already.
        For one that is, only what the question corrects of it."""
        so_far = a.entry.model_dump() if a.entry is not None else {}
        if a.entry is not None and a.entry.installments:
            day = a.entry.date or self.run.input_at.date()
            so_far = _as_total(a.entry.model_dump(), day)
            if a.entry.date is None and a.entry.purchase_date is None:
                so_far["date"] = None
        if so_far.get("person"):
            so_far["person"] = self._person(so_far["person"]).name
        if a.pending:
            return so_far, (await self._pending(a.pending))["id"]
        if a.transaction_id is not None:
            # Whether it is a repeat is what is missing. Any other question about an entry that is
            # recorded holds nothing up.
            return self.run.refused.get(a.transaction_id, (None, None))
        if a.pending is None:
            here = [
                one
                for one in await self.store.pending_entries()
                if one["id"] in self.run.answerable and one["thread_id"] == self.run.thread_id
            ]
            meant = [one for one in here if one["id"] == self.run.target] or here
            if len(meant) == 1 and not conflict(meant[0]["draft"], so_far):
                return so_far, meant[0]["id"]
        if a.entry is None:
            return None, None
        # With nothing said about when, an entry gets the day its message was sent.
        day = so_far.get("date") or self.run.input_at.date()
        return so_far | {"currency": self.settings.currency, "date": day}, None

    async def _discard_pending(self, a: DiscardPending) -> dict:
        pending = await self._pending(a.pending)
        if pending["status"] == "recorded":
            raise StoreError(f"P{a.pending} is recorded by now. Nothing was discarded.")
        if pending["status"] == "open":
            await self.store.discard_pending(a.pending, self.run.user.id, self.run.message_id)
        self.run.discarded.append(a.pending)
        self.run.changes.append(Change("Lançamento pendente descartado", done="descartado"))
        return {
            "ok": True,
            "status": "Its line in the chat says that it was discarded. If the new message is a "
            'tap, reply with "-". Otherwise say so in one short sentence.',
        }

    async def _send_receipt(self, a: SendReceipt) -> dict:
        tx = await self.store.get_transaction(a.transaction_id)
        if tx is None:
            raise StoreError(f"Entry #{a.transaction_id} does not exist.")
        attachment = await self.store.get_attachment(tx["receipt"]) if tx["receipt"] else None
        if attachment is None:
            raise StoreError(f"Entry #{a.transaction_id} has no stored receipt.")
        caption = f"Comprovante do lançamento #{tx['id']}: {tx['description']}"
        self.run.outbox.append(OutFile(attachment["id"], caption))
        return {"ok": True, "status": "The receipt will be shown under your reply."}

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

    async def _stay_quiet(self, a: StayQuiet) -> dict:
        if self.run.called:
            raise StoreError("They called you or replied to you: answer, in one short line.")
        if self.run.changes or self.run.outbox or self.run.before:
            raise StoreError("You have already acted on this message: end your turn as usual.")
        self.run.quiet = True
        return {"ok": True}

    async def _rename_category(self, a: RenameCategory) -> dict:
        result = await self.store.rename_category(a.category, a.new_name, a.description)
        self.run.changes.append(Change(f"Categoria {a.category} renomeada para {result['name']}"))
        return {"ok": True, **result}

    async def _offer_merge(self, a: OfferMerge) -> dict:
        source, target = (self.store.find_category(name) for name in (a.category, a.into))
        if source is None or target is None:
            missing = a.category if source is None else a.into
            raise StoreError(f"There is no category {missing!r}. {self._known()}")
        if source["id"] == target["id"]:
            raise StoreError(f"Both names are the same category, {source['name']!r}: say so.")
        offers = [item for item in self.run.outbox if isinstance(item, OutMerge)]
        if not any(item.source == source["id"] for item in offers):
            if len(offers) == MAX_OFFERS:
                raise StoreError(f"At most {MAX_OFFERS} merges are offered at once.")
            self.run.outbox.append(OutMerge(source["id"], target["id"]))
        return {
            "ok": True,
            "status": "Nothing was merged: they are still two categories. The button that merges them, "
            "with which goes where, will be shown under your reply. The whole reply is that it is "
            "left to confirm there: 'Para juntar, é só confirmar abaixo, Ana.'",
        }

    async def _offer_fixo(self, a: OfferFixo) -> dict:
        today = self.run.input_at.date()
        month, following = month_of(today), months_after(month_of(today), 1)
        said: dict[str, Any] = {
            name: getattr(a, name)
            for name in ("name", "counterparty", "day", "varies")
            if getattr(a, name) is not None
        }
        if a.amount is not None:
            said["cents"] = int(a.amount * 100)
        all_of_them = previstos.fixos(self.store.db)
        if a.what == "create":
            needed = ["name", "kind", "amount", "counterparty", "day"]
            needed += ["category"] if a.kind != "income" else []
            if missing := [name for name in needed if getattr(a, name) is None]:
                raise StoreError(
                    f"Nothing was offered: {', '.join(missing)} is missing. Ask with ask_question for "
                    "all that they did not say."
                )
            goes_on = [one for one in all_of_them if one.last is None or one.last >= month]
            for one in goes_on:
                if normalize(one.in_month(month).name) == normalize(a.name or ""):
                    raise StoreError(f"There is a fixo of that name already: F{one.id}.")
            expected = previstos.day_of(month, a.day or 1, 1)
            begins = a.from_month or (month if expected >= today else following)
            kind = a.kind or "expense"
            terms = Terms(
                month=begins,
                name=said["name"],
                counterparty=said["counterparty"],
                category=None,
                category_id=None,
                day=said["day"],
                cents=said["cents"],
                varies=bool(a.varies),
            )
            said = {name: getattr(terms, name) for name in ("name", "counterparty", "day", "cents", "varies")}  # fmt: skip
            said |= {"kind": kind, "category": None}
        else:
            fixo = next((one for one in all_of_them if one.id == a.fixo), None)
            if fixo is None or (fixo.last is not None and fixo.last < month):
                raise StoreError("Say in `fixo` which one it is, of the ones in the context.")
            if a.kind not in (None, fixo.kind):
                raise StoreError(
                    "The kind of a fixo does not change: they end it and create another."
                )
            now = previstos.one(self.store.db, fixo.id, month)
            waits = now is not None and now.status == "waiting"
            begins = max(a.from_month or (month if waits else following), fixo.first)
            if fixo.last is not None and begins > fixo.last:
                raise StoreError(f"F{fixo.id} ends in {fixo.last}, before that month.")
            kind, terms = fixo.kind, replace(fixo.in_month(begins), **said)
            if a.what == "change" and not said and a.category is None:
                raise StoreError("Nothing to change was given.")
        if begins < month:
            raise StoreError(
                "Months that are over stay as they were: from_month is this one or later."
            )
        if a.category is not None and a.what != "end":
            name = self._category(a.category)
            if self.store.find_category(name) is None:
                self.store.add_category(name)
                self._new_category(name)
            said["category"] = name
            terms = replace(terms, category=name)
        offer = OutFixo(
            a.what,
            begins,
            offer_said(a.what, kind, terms, begins),
            None if a.what == "create" else a.fixo,
            None if a.what == "end" else said,
        )
        offers = [item for item in self.run.outbox if isinstance(item, OutFixo)]
        if offer not in offers:
            if len(offers) == MAX_OFFERS:
                raise StoreError(f"At most {MAX_OFFERS} are offered at once.")
            self.run.outbox.append(offer)
        return {
            "ok": True,
            "status": "Nothing was done yet. The button will be shown under your reply, and says what it "
            "does. The whole reply is that it is left to confirm there: 'Para confirmar, use o botão "
            "abaixo, Ana.'",
        }

    async def _dismiss_previsto(self, a: DismissPrevisto) -> dict:
        try:
            one = dismiss(self.store, *a.previsto, self.run.user.id)
        except NotExpected as exc:
            raise StoreError(
                "There is no such previsto: the context has the ones that wait."
            ) from exc
        except TooLate as exc:
            raise StoreError(f"Nothing was done. Tell them so: {exc}") from exc
        self.run.changes.append(Change(f"{previstos.sentence(one)}."))
        return {
            "ok": True,
            "status": "The system says so in the chat. Unless the new message calls or answers you, reply "
            'with "-".',
        }

    async def _remember(self, a: Remember) -> dict:
        note_id = await self.store.add_note(a.text, self.run.user.id)
        self.run.changes.append(Change(f"Nota de memória registrada: {a.text}"))
        return {"ok": True, "note_id": note_id}
