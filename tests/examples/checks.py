"""Whether what came of a message is what the example expects, and whether what nheww wrote keeps
the rules of tone. Each finding is a line for whoever runs the examples."""

from __future__ import annotations

import re
from collections.abc import Sequence
from decimal import Decimal
from typing import Any

from nheww.engine import MSG_EMPTY, MSG_ERROR, MSG_UNREAD
from nheww.text import METHOD_NAMES, normalize, parse_amount
from tests.examples.casa import Seen
from tests.examples.example import (
    AccountIs,
    Asked,
    CardIs,
    Changed,
    CotaIs,
    Created,
    Discarded,
    Downloaded,
    Either,
    Entry,
    Expected,
    FixoIs,
    FixoOffered,
    FormOffered,
    MergeOffered,
    MetaIs,
    Nothing,
    Offered,
    Recorded,
    RelatorioIs,
    Remembered,
    RemovalOffered,
    Renamed,
    Replied,
    SentReceipt,
    Settled,
    has,
)

# What may not change in an entry without the example saying so.
WATCHED = ("kind", "amount", "date", "time", "counterparty", "category", "method", "card", "person", "installments", "installment", "notes", "status")


# ---- values --------------------------------------------------------------------------------------


def matches(expected: Any, value: Any) -> bool:
    if isinstance(expected, tuple):
        return any(matches(one, value) for one in expected)
    if isinstance(expected, has):
        return all(normalize(word) in normalize(str(value or "")) for word in expected.words)
    if expected is None or value is None:
        return expected is value
    if isinstance(expected, str):
        return normalize(expected) == normalize(str(value))
    return expected == value


def figures_in(text: str) -> set[Decimal]:
    """The numbers of a text, written the Brazilian way: "R$ 1.234,56" is 1234.56."""
    found = re.findall(r"\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:,\d+)?", text)
    return {Decimal(number.replace(".", "").replace(",", ".")) for number in found}


def _money(value: Any) -> str:
    return f"{Decimal(str(value)):.2f}"


def _wanted(fields: dict[str, Any]) -> dict[str, Any]:
    """Amounts as the store gives them, "45.00"."""
    out = dict(fields)
    if "amount" in out:
        amount = out["amount"]
        out["amount"] = tuple(map(_money, amount)) if isinstance(amount, tuple) else _money(amount)
    return out


def _differences(wanted: dict[str, Any], entry: dict[str, Any]) -> list[str]:
    return [
        f"{name}: expected {_say(value)}, got {_say(entry.get(name))}"
        for name, value in wanted.items()
        if not matches(value, entry.get(name))
    ]


def _say(value: Any) -> str:
    if isinstance(value, tuple):
        return " or ".join(map(_say, value))
    return "none" if value is None else str(value)


# ---- the outcome ---------------------------------------------------------------------------------


def judge(expected: Sequence[Expected], seen: Seen) -> list[str]:
    """What is not as expected; empty when everything is."""
    for one in expected:
        if isinstance(one, Either):
            rest = [other for other in expected if other is not one]
            return min((judge([*rest, *outcome], seen) for outcome in one.outcomes), key=len)

    def of(kind: type) -> list[Any]:
        return [one for one in expected if isinstance(one, kind)]

    for reply in seen.replies:
        if reply.startswith((MSG_ERROR, MSG_EMPTY, MSG_UNREAD)):
            return [f"nheww gave up: {reply}"]
    found = _recorded([entry for one in of(Recorded) for entry in one.entries], seen)
    found += _changed(of(Changed), of(Renamed), seen)
    found += _asked(of(Asked), seen)
    found += _others(of(Remembered), of(Renamed), of(SentReceipt), seen)
    found += _created(of(Created), of(Renamed), seen)
    merges = [f"Juntar {one.category} com {one.into}? Fica tudo em {one.into}." for one in of(MergeOffered)]
    if sorted(merges) != sorted(seen.merges):
        found.append(f"merges offered: {', '.join(seen.merges) or 'none'}, not {', '.join(merges) or 'none'}")
    found += _fixos(of(FixoOffered), seen)
    found += _downloads(of(Downloaded), seen)
    found += _metas(of(MetaIs), seen)
    found += _kept("cota", [(one.name, {"limit": one.limit}) for one in of(CotaIs)], seen.cotas)
    found += _kept("fixo", [(one.name, one.fields) for one in of(FixoIs)], seen.kept_fixos)
    found += _kept("account", [(one.name, one.fields) for one in of(AccountIs)], seen.accounts)
    found += _kept("card", [(one.name, one.fields) for one in of(CardIs)], seen.cards)
    forms = [one.about for one in of(FormOffered)]
    if len(forms) != len(seen.forms) or not all(any(f"{name}." in said for said in seen.forms) for name in forms):
        found.append(f"lines that only open a form: {', '.join(seen.forms) or 'none'}, not {', '.join(forms) or 'none'}")
    found += _kept("relatório", [(one.name, one.fields) for one in of(RelatorioIs)], seen.relatorios)
    wanted = [one.said for one in of(RemovalOffered)]
    if len(wanted) != len(seen.removals) or not all(any(matches(one, said) for said in seen.removals) for one in wanted):
        found.append(f"buttons that remove: {', '.join(seen.removals) or 'none'}, not {', '.join(map(_say, wanted)) or 'none'}")
    settled = {one.name: one.status for one in of(Settled)}
    if settled != seen.settled:
        found.append(f"previstos settled: {seen.settled or 'none'}, not {settled or 'none'}")
    if seen.discarded != len(of(Discarded)):
        found.append(f"pending entries given up: {seen.discarded}, not {len(of(Discarded))}")
    found += _offered({number for one in of(Offered) for number in one.entries}, set(seen.offered))
    if of(Nothing):
        said = [*seen.replies, *(question["text"] for question in seen.questions)]
        return found + [f"nothing should be said, but nheww wrote: {text}" for text in said]
    # The line of a new entry is its confirmation, and of a previsto that was settled the program says
    # so. `replied(without=...)` by itself only says what a reply, if there is one, must not have in it.
    awaited = [one for one in of(Replied) if one.figures or one.mentions or not one.without]
    told = any(before != after for before, after in (seen.metas, seen.cotas, seen.kept_fixos, seen.accounts, seen.cards, seen.relatorios, seen.categories)) or seen.forms
    if not seen.replies and (awaited or not (seen.questions or seen.receipts or seen.downloads or seen.new or seen.settled or told)):
        found.append("there was no reply")
    for one in of(Replied):
        found += _replied(one, "\n".join(seen.replies))
    return found


def _fixos(wanted: list[FixoOffered], seen: Seen) -> list[str]:
    if len(wanted) != len(seen.fixos):
        return [f"buttons for fixos: {seen.fixos or 'none'}, not {len(wanted)}"]
    return [
        f"button for a fixo, {line}"
        for one, shown in zip(wanted, seen.fixos, strict=True)
        for line in _differences(_wanted(one.fields | {"what": one.what}), shown)
    ]


def _downloads(wanted: list[Downloaded], seen: Seen) -> list[str]:
    if len(wanted) != len(seen.downloads):
        return [f"links to download: {seen.downloads or 'none'}, not {len(wanted)}"]
    none = {"period": seen.day[:7], "words": "", "kind": None, "categories": [], "person": None, "method": None, "format": "xlsx"}
    return [
        f"link to download, {line}"
        for one, shown in zip(wanted, seen.downloads, strict=True)
        for line in _differences(none | one.fields | {"entries": one.entries}, shown)
    ]


def _metas(wanted: list[MetaIs], seen: Seen) -> list[str]:
    before, after = seen.metas
    changed = {number: one for number, one in after.items() if before.get(number) != one}
    found = [f"meta removed: {one['name']}" for number, one in before.items() if number not in after]
    for one in wanted:
        number = next((key for key, now in changed.items() if matches(one.name, now["name"])), None)
        if number is None:
            found.append(f"meta not created or changed: {_say(one.name)}")
            continue
        now = changed.pop(number)
        fields = before.get(number, {}) | {"name": one.name} | {
            name: _money(value) if name in ("amount", "saved") else value for name, value in one.fields.items()
        }
        found += [f"meta {now['name']}, {line}" for line in _differences(fields, now)]
    return found + [f"meta created or changed without being expected: {one}" for one in changed.values()]


def _kept(what: str, wanted: list[tuple[Any, dict[str, Any]]], seen: tuple[dict[int, dict[str, Any]], dict[int, dict[str, Any]]]) -> list[str]:
    """The cotas, the fixos or the relatórios that were created or changed."""
    before, after = seen
    changed = {number: one for number, one in after.items() if before.get(number) != one}
    found = [f"{what} removed: {one['name']}" for number, one in before.items() if number not in after]
    for name, fields in wanted:
        number = next((key for key, now in changed.items() if matches(name, now["name"])), None)
        if number is None:
            found.append(f"{what} not created or changed: {_say(name)}")
            continue
        now = changed.pop(number)
        money = {field: _money(value) if field in ("amount", "limit") else value for field, value in fields.items()}
        found += [f"{what} {now['name']}, {line}" for line in _differences(money, now)]
    return found + [f"{what} created or changed without being expected: {one}" for one in changed.values()]


def _recorded(wanted: list[Entry], seen: Seen) -> list[str]:
    left = list(seen.new)
    found = []
    for entry in wanted:
        fields = _fields(entry, seen)
        if not left:
            found.append(f"not recorded: {describe_entry(fields)}")
            continue
        nearest = min(left, key=lambda one: len(_differences(fields, one)))
        left.remove(nearest)
        found += [f"entry #{nearest['id']}, {line}" for line in _differences(fields, nearest)]
        if entry.receipt and not nearest["receipt"]:
            found.append(f"entry #{nearest['id']} does not have the file as its receipt")
    return found + [f"recorded without being expected: {describe_entry(entry)}" for entry in left]


def _fields(entry: Entry, seen: Seen) -> dict[str, Any]:
    """What is checked of an expected entry (see example.py for what is not said)."""
    fields = {
        "kind": entry.kind, "amount": entry.amount, "counterparty": entry.counterparty,
        "category": entry.category, "time": entry.time, "description": entry.description,
        "notes": entry.notes, "card": entry.card, "account": entry.account, "to_account": entry.to_account,
    }
    fields = {name: value for name, value in fields.items() if value is not None}
    return _wanted(fields) | {
        "date": entry.date or seen.day,
        "person": entry.person or seen.sender,
        "method": entry.method,
        "installments": entry.installments if entry.installments else (None, 1),
        "installment": entry.installment,
    }


def _changed(wanted: list[Changed], names: list[Renamed], seen: Seen) -> list[str]:
    found = []
    expected = {one.entry: _wanted(one.fields) for one in wanted}
    follow = {one.old: one.new for one in names}  # a renamed category takes its entries along
    for number, before in seen.before.items():
        after = seen.after[number]
        before = before | {"category": follow.get(before["category"], before["category"])}
        fields = expected.get(number, {})
        found += [f"entry #{number}, {line}" for line in _differences(fields, after)]
        found += [
            f"entry #{number} changed without being expected, {name}: "
            f"{_say(before[name])} became {_say(after[name])}"
            for name in WATCHED
            if name not in fields and before[name] != after[name]
        ]
    return found


def _asked(wanted: list[Asked], seen: Seen) -> list[str]:
    if wanted and not seen.questions:
        return ["asked nothing"]
    left = list(seen.questions)
    found = []
    for one in wanted:
        if not left:
            found.append("asked fewer questions than expected")
            break
        nearest = min(left, key=lambda question: len(_unlike(one, question, seen)))
        left.remove(nearest)
        found += _unlike(one, nearest, seen)
    return found + [f"asked without being expected: {question['text']}" for question in left]


def _unlike(one: Asked, question: dict[str, Any], seen: Seen) -> list[str]:
    """What a question has not of what was expected of it."""
    found = []
    about = one.about
    if about == "new":
        about = seen.new[-1]["id"] if seen.new else None
    if about is not None and question["about"] != about:
        found.append(f"the question is about entry {_say(question['about'])}, not #{about}")
    draft = question["draft"] or {}
    if (one.known or one.missing) and not draft:
        found.append("the question does not show what is known of the entry")
    else:
        shown = draft | ({"amount": _money(draft["amount"])} if draft.get("amount") else {})
        found += [f"shown with the question, {line}" for line in _differences(_wanted(one.known), shown)]
        found += [f"{name} is shown as known: {draft[name]}" for name in one.missing if draft.get(name)]
    options = question["options"] or []
    found += [
        f"{_say(offer)} is not among the options: {' | '.join(options) or 'none'}"
        for offer in one.offers
        if not any(_mentioned(offer, option) for option in options)
    ]
    found += [f"the question does not mention {_say(word)}" for word in one.mentions if not _mentioned(word, question["text"])]
    return found


def _others(notes: list[Remembered], names: list[Renamed], receipts: list[SentReceipt], seen: Seen) -> list[str]:
    found = []
    left = list(seen.notes)
    for one in notes:
        kept = next((note for note in left if matches(has(*one.words), note)), None)
        if kept is None:
            found.append(f"not remembered: {_say(has(*one.words))}")
        else:
            left.remove(kept)
    found += [f"remembered without being expected: {note}" for note in left]
    before, after = seen.categories
    found += [
        f"category {one.old} was not renamed to {one.new}"
        for one in names
        if one.old in after or one.new not in after
    ]
    if gone := before - after - {one.old for one in names}:
        found.append(f"categories renamed without being expected: {', '.join(sorted(gone))}")
    for one in receipts:
        file = seen.files.get(seen.after[one.entry]["receipt"]) if one.entry in seen.after else None
        if file is None or file not in seen.receipts:
            found.append(f"the receipt of #{one.entry} was not shown")
    if seen.receipts and not receipts:
        found.append("a receipt was shown without being expected")
    return found


def _created(wanted: list[Created], names: list[Renamed], seen: Seen) -> list[str]:
    before, after = seen.categories
    left = after - before - {one.new for one in names}
    found = []
    for one in wanted:
        made = next((name for name in sorted(left) if one.name is None or matches(one.name, name)), None)
        if made is None:
            found.append(f"category not created: {_say(one.name) if one.name else 'any'}")
        left.discard(made)
    return found + [f"category created without being expected: {name}" for name in sorted(left)]


def _offered(wanted: set[int], offered: set[int]) -> list[str]:
    return [
        *(f"#{number} was not offered for exclusion" for number in sorted(wanted - offered)),
        *(f"#{number} was offered for exclusion without being expected" for number in sorted(offered - wanted)),
    ]


def _mentioned(word: Any, text: str) -> bool:
    words = word if isinstance(word, tuple) else (word,)
    return any(normalize(one) in normalize(text) for one in words)


def _claimed(word: str, text: str) -> bool:
    """Is it said, and not denied? "Ainda não foi excluído" is what nheww should say. With its accents,
    if the word has any: the button that "exclui a compra" is not "excluí a compra"."""
    word, text = word.lower(), text.lower()
    if normalize(word) == word:
        text = normalize(text)
    return any(not re.search(r"\bn[ãa]o\s+$", text[: found.start()]) for found in re.finditer(re.escape(word), text))


def _replied(wanted: Replied, reply: str) -> list[str]:
    there = figures_in(reply)
    return [
        *(f"the reply does not have {_money(one)}" for one in wanted.figures if Decimal(str(one)) not in there),
        *(f"the reply does not mention {_say(one)}" for one in wanted.mentions if not _mentioned(one, reply)),
        *(f"the reply mentions {one}" for one in wanted.without if _claimed(one, reply)),
    ]


# ---- the rules of tone (prompts.py, "How you talk") -------------------------------------------------

_MARKS = ("✅", "⚠", "❌")
_EMOJI = re.compile("[\U0001f000-\U0001faff\u2600-\u27bf\u2b00-\u2bff\u2139\u231a-\u23ff]")
# Two of these in one text: it is in English. None of them is a Portuguese word.
_ENGLISH = re.compile(r"\b(the|and|you|your|was|were|is|this|that|with|for|from|have|please|entry|recorded|spent|expenses|month)\b", re.I)
_INTERNAL = re.compile(
    r"\b(credit_card|debit_card|bank_transfer|direct_debit|unknown|expense|income|counterparty|"
    r"possible_duplicate|ledger|livro|[a-z]+_(?:transactions?|ledger|question|receipt|category))\b"
)
_SLANG = re.compile(r"\b(pra|pro|tá|opa|valeu|fechou(?!(?: \w+)? em\b)|beleza)\b", re.I)  # "fevereiro fechou em R$ 877,15" is none
_FILLER = re.compile(r"^\W*(claro|com certeza|ótima pergunta|fico feliz|prezad[oa]|segue abaixo|conforme solicitado)\b", re.I | re.M)
_AMOUNT = re.compile(r"R\$\s*(\d[\d.]*(?:,\d+)?)|(\d[\d.]*(?:,\d+)?)\s+rea(?:is|l)\b|(\d[\d.]*,\d\d)\b")


def tone_of(text: str, *, question: bool = False) -> list[str]:
    """The rules that hold for anything nheww writes, a reply or a question."""
    found = []
    if "!" in text:
        found.append("an exclamation mark")
    for line in text.splitlines():
        for mark in _EMOJI.finditer(line):
            if mark[0] not in _MARKS:
                found.append(f"an emoji other than the three status marks: {mark[0]}")
            elif line[: mark.start()].strip():
                found.append(f"a status mark that does not begin its line: {mark[0]}")
    english = {word.lower() for word in _ENGLISH.findall(text)}
    if len(english) > 1 or _INTERNAL.search(text):
        words = sorted(english) if len(english) > 1 else [_INTERNAL.search(text)[0]]
        found.append(f"not Portuguese: {', '.join(words)}")
    if slang := _SLANG.search(text) or _FILLER.search(text):
        found.append(f"slang or filler: {slang[0].strip()}")
    if "—" in text:
        found.append("a dash between sentences")
    if ours := re.search(r"\b(?:gastamos|recebemos)\b", text, re.I) if not question else None:
        found.append(f"counts itself among the people: {ours[0]}")
    if "com sucesso" in text.lower():
        found.append("the wording of a system: com sucesso")
    if re.search(r"\*\*|^#+ |^\|.*\|$", text, re.M):
        found.append("Markdown")
    if not question and "?" in text:
        found.append("a question in the reply, which only ask_question may ask")
    return found


_HABIT = re.compile(r"\b(?:mantive|vezes|vez|outras?|outros?|costum\w+|sempre)\b", re.I)


def _repeats(reply: str, seen: Seen) -> list[str]:
    """What the reply says of the entries shown under it that their list already says. What a
    correction changed may be said, and so may the number of an entry when the person called it by its number."""
    found = []

    def news(entry: dict[str, Any], name: str) -> bool:
        if entry["id"] not in seen.after:
            return True  # a parcela of now, shown for a purchase that was corrected
        before = seen.before.get(entry["id"])
        return before is not None and before[name] != entry[name]

    shown = seen.shown
    amounts = {parse_amount(entry["amount"]) for entry in shown if not news(entry, "amount")}
    for match in _AMOUNT.finditer(reply):
        number = next(group for group in match.groups() if group).rstrip(".")
        if figures_in(number) & amounts:
            found.append(f"repeats the amount: {match[0]}")
    # A remark, in the second paragraph or about a habit, may name the category. So may the reply
    # to an answer: the line that was completed stays where it was, out of sight by now.
    # "Coloquei em Energia do Vale" names the company, not the category "Energia".
    first = "" if seen.answered or _HABIT.search(reply) else reply.split("\n\n")[0]
    for entry in shown:
        year, month, day = str(entry["date"]).split("-")
        # The day at home of a receipt in Brasília's time is not the one it prints: worth saying.
        converted = "Brasília" in reply
        if not news(entry, "date") and not converted and re.search(rf"\b{day}/{month}\b", reply):
            found.append(f"repeats the date: {day}/{month}")
        number = rf"#\s?{entry['id']}\b|\blançamento (?:número )?{entry['id']}\b"
        if re.search(number, reply, re.I) and not re.search(number, seen.said, re.I):
            found.append(f"repeats the number: {entry['id']}")
        # One that was created for this message is news: that it exists now answers whoever asked for it.
        known = entry["category"] in seen.categories[0] and not news(entry, "category")
        if known and re.search(rf"\b(?:em|na categoria|categoria)\s+{re.escape(entry['category'])}\b", first.replace(entry["counterparty"], ""), re.I):
            found.append(f"repeats the category: {entry['category']}")
        method = None if news(entry, "method") else METHOD_NAMES.get(entry["method"])
        # "Anotei o Pix para a Ronalda" names what it was; "no Pix" says how it was paid.
        if method and re.search(rf"\b(?:no|na|em|por|via|com|pelo)\s+(?:cartão de\s+)?{method}\b", reply, re.I):
            found.append(f"repeats the payment method: {method}")
    return list(dict.fromkeys(found))


def tone(seen: Seen, expected: Sequence[Expected] = ()) -> list[str]:
    """The rules of tone, on everything nheww wrote in answer to one message, but for what is `expected` to be said."""
    allowed = [word for one in expected if isinstance(one, Replied) for word in one.repeats]
    reply = "\n\n".join(seen.replies)
    found = tone_of(reply)
    for question in seen.questions:
        found += tone_of("\n".join([question["text"], *(question["options"] or [])]), question=True)
    if reply:
        saved = seen.before != seen.after or seen.notes or seen.categories[0] != seen.categories[1]
        kept = {number: entry for number, entry in seen.after.items() if number in seen.before}
        # A remark may be all there is to say of an entry that was only recorded.
        only_recorded = seen.new and kept == seen.before
        claims = re.search(r"\b(?:registrei|anotei)\b", reply, re.I)
        if saved and (claims or not only_recorded) and "✅" not in reply:
            found.append("something was saved, and no line of the reply begins with ✅")
        # Beside a question about another entry it reads well: "✅ Registrei o pão. E o Pix?"
        if claims and only_recorded and not seen.waits and not seen.questions:
            found.append("says that it recorded what the line shows, and nobody had called it")
        found += [
            line for line in _repeats(reply, seen)
            if not any(re.search(rf"(?<![\d.,]){re.escape(word)}\b", line, re.I) for word in allowed)
        ]  # fmt: skip
    return [f"tone: {line}" for line in dict.fromkeys(found)]


# ---- in words ------------------------------------------------------------------------------------


def describe_entry(entry: dict[str, Any]) -> str:
    names = ("kind", "amount", "counterparty", "category", "method", "date", "time", "person", "installments", "installment", "description", "notes")
    parts = [_say(entry[name]) for name in names if entry.get(name) not in (None, (None, 1))]
    return (f"#{entry['id']} " if entry.get("id") else "") + " · ".join(parts)


def describe_expected(expected: Sequence[Expected], seen: Seen) -> list[str]:
    out = []
    for one in expected:
        match one:
            case Recorded(entries):
                out += [f"recorded: {describe_entry(_fields(entry, seen))}" for entry in entries]
            case Changed(number, fields):
                out.append(f"entry #{number} changed: " + ", ".join(f"{name} {_say(value)}" for name, value in fields.items()))
            case Asked():
                details = [
                    f"about {one.about}" if one.about else "",
                    f"missing {', '.join(one.missing)}" if one.missing else "",
                    "known " + ", ".join(f"{k} {_say(v)}" for k, v in one.known.items()) if one.known else "",
                    f"offering {', '.join(map(_say, one.offers))}" if one.offers else "",
                    f"mentioning {', '.join(map(_say, one.mentions))}" if one.mentions else "",
                ]
                out.append(": ".join(filter(None, ["a question", "; ".join(filter(None, details))])))
            case Replied():
                details = [
                    f"with {', '.join(map(_money, one.figures))}" if one.figures else "",
                    f"mentioning {', '.join(map(_say, one.mentions))}" if one.mentions else "",
                    f"without {', '.join(one.without)}" if one.without else "",
                ]
                out.append(" ".join(filter(None, ["a reply", *details])))
            case Remembered(words):
                out.append(f"remembered: {_say(has(*words))}")
            case Renamed(old, new):
                out.append(f"category {old} renamed to {new}")
            case SentReceipt(number):
                out.append(f"the receipt of #{number} shown")
            case Discarded():
                out.append("a pending entry given up")
            case Offered(entries):
                out.append("offered for exclusion: " + ", ".join(f"#{number}" for number in entries))
            case Created(name):
                out.append(f"category created: {_say(name) if name else 'any'}")
            case MergeOffered(category, into):
                out.append(f"offered to merge: {category} into {into}")
            case Downloaded(entries, fields):
                out.append(f"a link that downloads {entries}: " + ", ".join(f"{key} {_say(value)}" for key, value in fields.items()))
            case MetaIs(name, fields):
                out.append(f"meta {_say(name)}: " + ", ".join(f"{key} {_say(value)}" for key, value in fields.items()))
            case Nothing():
                out.append("nothing at all")
            case Either(outcomes):
                out.append("either " + ", or ".join("; ".join(describe_expected(o, seen)) for o in outcomes))
    return out


def describe_seen(seen: Seen) -> list[str]:
    out = [f"recorded: {describe_entry(entry)}" for entry in seen.new]
    for number, before in seen.before.items():
        after = seen.after[number]
        if lines := [f"{name} {_say(before[name])} -> {_say(after[name])}" for name in (*WATCHED, "description", "time") if before[name] != after[name]]:
            out.append(f"entry #{number} changed: {', '.join(lines)}")
    out += [f"meta: {one}" for number, one in seen.metas[1].items() if seen.metas[0].get(number) != one]
    out += [f"remembered: {note}" for note in seen.notes]
    if seen.receipts:
        out.append("a receipt was shown")
    if seen.offered:
        out.append("offered for exclusion: " + ", ".join(f"#{number}" for number in seen.offered))
    if made := seen.categories[1] - seen.categories[0]:
        out.append(f"categories created or renamed: {', '.join(sorted(made))}")
    out += [f"offered: {text}" for text in seen.merges]
    out += [f"a link to download: {one}" for one in seen.downloads]
    if seen.discarded:
        out.append(f"pending entries given up: {seen.discarded}")
    for question in seen.questions:
        about = f" (about #{question['about']})" if question["about"] else ""
        options = f" [{' | '.join(question['options'])}]" if question["options"] else ""
        known = {name: value for name, value in (question["draft"] or {}).items() if value and name != "currency"}
        out.append(f"asked{about}: {question['text']}{options}" + (f" {known}" if known else ""))
    return out or ["nothing was recorded, changed or asked"]
