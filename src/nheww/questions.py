"""What a conferência asks people: one question for all the movimentos that the bank calls the same, in words, with the
answers that a tap can give.

A question is no row of its own. It is worked out of the doubts that are open (`conferencias.Waiting`), so what is answered,
told in the conversa or corrected meanwhile is asked no more, wherever it is looked at. It is found by any of its doubts, and
an answer to it settles all of the doubts that it has by then, or the one that somebody says it is about.

**An answer is whole**: what a tap records has its contraparte, its description and its categoria (`Option.gives`). Where the
bank names nobody there is no such answer, and people say it in their own words (answering.py) or in the form.

**Another kind of question** is another `why`, with what it says in `_asked` and its answers in `Asking._options`. What an answer does is
Reconciling.answer.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from functools import cached_property
from typing import Any

from . import bankwords, confirming, faturas, filing
from .cartoes import Cartoes
from .comparing import Entered
from .conferencias import Waiting, all_waiting, answered, bank_of
from .contas import Contas
from .inparcelas import Ahead, InParcelas, Row
from .previstos import Previsto
from .settling import FILED, New, may_be_new
from .store import Store
from .text import MONTHS, fmt_cents, normalize

PLAIN = ("what_for", "unclear")  # all that is asked is what it was
ONE_EACH = ("which", "expected", "twice", "ahead", "not_come")  # about one movimento and no other
SHOWN = 5  # categorias offered at once; the others are a tap away
OTHER, LEAVE, SAME = "other", "leave", "same"


@dataclass(frozen=True)
class Option:
    """An answer that a tap gives. `gives`: the lançamento it makes; `entry`: the one it says it is; with neither, it is
    OTHER (none of what was offered) or LEAVE (no lançamento is to be made)."""

    code: str
    label: str
    gives: New | None = None
    entry: int | None = None
    previsto: Previsto | None = None
    excludes: bool = False  # something, which nobody does but with a tap


@dataclass(frozen=True)
class Question:
    doubts: tuple[Waiting, ...]  # by day
    said: str
    options: tuple[Option, ...]
    more: tuple[Option, ...] = ()  # the less likely ones, behind `more_called`
    more_called: str = ""

    @property
    def by_tap(self) -> bool:
        """Do only its answers serve? One of them excludes a lançamento, or there is nothing else to say."""
        return self.doubts[0].why == "not_come" or any(one.excludes for one in self.options)

    @property
    def id(self) -> int:
        """Any of its doubts finds it. This one is the first."""
        return self.doubts[0].id

    def option(self, code: str) -> Option | None:
        every = (*self.options, *self.more, Option(LEAVE, ""))
        return next((one for one in every if one.code == code), None)


def key(one: Waiting) -> tuple[Any, ...]:
    """Doubts with the same one are one question."""
    if one.why in ONE_EACH or not one.called:
        return ("one", one.movimento)
    way = one.cents > 0
    # Of money that changed place it matters which conta it was.
    return (one.called, way) if one.why in PLAIN else (one.called, way, one.why, one.conta)


def grouped(doubts: Sequence[Waiting]) -> list[tuple[Waiting, ...]]:
    """One whose answer may come with that of another (`waits_for`) is not asked about while that one is."""
    groups: dict[tuple[Any, ...], list[Waiting]] = {}
    there = {one.movimento for one in doubts}
    for one in doubts:
        if one.draft.get("waits_for") in there:
            continue
        groups.setdefault(key(one), []).append(one)
    return [tuple(those) for those in groups.values()]


def party_of(one: Waiting) -> str | None:
    """Who is on the other side, as far as that is known."""
    return one.counterparty or bankwords.name(one.text)


def method_of(one: Waiting) -> str:
    return "credit_card" if one.conta < 0 else bankwords.method(one.text) or one.method


class Asking:
    """The questions as they are at this moment: not to be kept for later, because what it read of the ledger it reads once."""

    def __init__(self, store: Store) -> None:
        self._store, self._db = store, store.db

    def of(self, number: int) -> list[Question]:
        """All that a conferência asks, in the order in which it does."""
        return [self._question(those) for those in grouped(all_waiting(self._db, number))]

    def now(self, number: int) -> tuple[Question, int, int] | None:
        """The question of now, which one it is and of how many. What was answered counts. While an extrato that joined is compared they are
        the ones that people were asked before, and what it brings comes after them."""
        every = grouped(all_waiting(self._db, number))
        asks = self._db.value("SELECT step <> 'comparing' FROM conferencias WHERE id = ?1", number)
        groups = [those for those in every if asks or any(one.asked for one in those)]
        if not groups:
            return None
        left = {key(those[0]) for those in groups}
        done = {key(one) for one in answered(self._db, number)} - left
        return self._question(groups[0]), len(done) + 1, len(done) + len(groups)

    def with_doubt(self, one: Waiting, *, alone: bool = False) -> Question:
        """The question that an open doubt belongs to, or about it `alone`."""
        those = [one]
        if not alone and one.status == "open":
            every = all_waiting(self._db, one.conferencia)
            those = [other for other in every if key(other) == key(one)]
        return self._question(those)

    # --- one question ----------------------------------------------------------------------------------

    def _question(self, those: Sequence[Waiting]) -> Question:
        first = those[0]
        if first.why == "not_come":
            return self._not_come(first)
        if first.why == "ahead" and (rest := InParcelas(self._store).ahead(first)):
            return self._ahead(first, rest)
        known = [dict(e) for e in self._entries(first)] if first.why in ("which", "twice") else []
        expected = self.expected(first) if first.why == "expected" else []
        plain = first.why in PLAIN or (first.why in ONE_EACH and not known and not expected)
        said = f"{_happened(those, self._db.today())} "
        if plain:
            options, more = self._categorias(first)
            called = "Foi um estorno" if first.cents > 0 and first.conta > 0 else "Outra categoria"
            return Question(tuple(those), said + _of_what(those), options, more, called)
        return Question(
            tuple(those),
            said + self._asked(first, known, expected),
            self._options(first, known, expected),
        )

    def _ahead(self, one: Waiting, rest: Sequence[Ahead]) -> Question:
        said = f"{_happened([one], self._db.today())} "
        single = len(rest) == 1
        what = f"É o pagamento adiantado {_of_those(rest[0])}?" if single else "É o pagamento adiantado de qual compra?"  # fmt: skip
        return Question(
            (one,),
            said + what,
            (
                *(
                    Option(f"ahead:{each.rows[0].id}", "Sim" if single else _capital(_those(each)), excludes=True)
                    for each in rest
                ),
                Option(OTHER, "Não, foi outra coisa" if single else "Nenhuma destas"),
            ),
        )  # fmt: skip

    def _not_come(self, one: Waiting) -> Question:
        """About a parcela that is not on its fatura (inparcelas.py)."""
        parcelas = InParcelas(self._store)
        its, rows = parcelas.rest(one)
        number, count = one.parcela or (1, 1)
        month = MONTHS[int((one.month or "0000-01")[5:]) - 1]
        said = f"A parcela {number} de {count} de {its.party}, {_reais(one.cents)}, não veio na fatura de {month}. "
        several = len(rows) > 1
        if one.draft.get("ahead") is None:
            return Question(
                (one,),
                said + "O que aconteceu?",
                (
                    Option("later", "Ainda vai vir"),
                    Option("ahead", "Já foi paga antes"),
                    Option("cancelled", "A compra foi cancelada", excludes=True),
                ),
            )
        if one.draft["ahead"] == "asked" and several:
            return Question(
                (one,),
                said + "O que foi pago antes?",
                (
                    Option("ahead:one", "Só esta parcela"),
                    Option("ahead:rest", f"Todas, da {rows[0].number} à {rows[-1].number}"),
                ),
            )
        paid = f"Em qual fatura foram pagas as parcelas da {rows[0].number} à {rows[-1].number}?" if one.draft["ahead"] == "rest" and several else "Em qual fatura ela foi paga?"  # fmt: skip
        return Question(
            (one,),
            said + paid,
            tuple(
                Option(f"paid:{each}", "Nesta mesma" if each == one.month else f"Na de {MONTHS[int(each[5:]) - 1]}", excludes=True)
                for each in parcelas.before(one)
            ),
        )  # fmt: skip

    def _asked(
        self, one: Waiting, known: Sequence[dict[str, Any]], expected: Sequence[Previsto]
    ) -> str:
        came_in = one.cents > 0
        match one.why:
            case "which" if len(known) == 1 and one.parcela and one.cents < 0:
                return f"É da compra {_entry(known[0])}, que já está registrada?"
            case "which" if one.parcela and one.cents < 0:
                return "É de uma destas compras, que já estão registradas?"
            case "which" if len(known) == 1:
                return f"É o mesmo que {_entry(known[0])}, que já está registrado?"
            case "which":
                return "É um destes, que já estão registrados?"
            case "twice":
                listed = " e ".join(_entry(e) for e in known)
                return f"Parece que esta transferência interna foi contada duas vezes: {listed}. É a mesma?"
            case "expected" if len(expected) == 1:
                [fixo] = expected
                return f"É o fixo {fixo.name}, previsto para {fixo.day:%d/%m}?"
            case "expected":
                return "É um destes fixos?"
            case "fatura":
                return "É de qual cartão?" if self._cartoes else "Foi pagamento de fatura?"
            case "cash":
                return "Foi depósito em dinheiro?" if came_in else "Foi saque?"
            case "yield":
                return "O banco pegou de volta um rendimento?"
        return "Veio de qual conta de vocês?" if came_in else "Foi para qual conta de vocês?"

    def _options(
        self, one: Waiting, known: Sequence[dict[str, Any]], expected: Sequence[Previsto]
    ) -> tuple[Option, ...]:
        came_in, party = one.cents > 0, party_of(one)
        method = method_of(one)
        bank = bank_of(self._db, one.conta)

        def moved(counterparty: str, description: str, how: str = method, **more: int) -> New:
            return New("transfer", counterparty, (), how, description, **more)

        yes, no = "Sim", "Não, foi outra coisa"
        match one.why:
            case "which":
                single = len(known) == 1
                yes, no, none = (
                    ("É essa", "É outra compra", "Nenhuma destas")
                    if one.parcela and one.cents < 0
                    else ("É o mesmo", "É outro", "Nenhum destes")
                )
                return (
                    *(
                        Option(f"same:{e['id']}", yes if single else _entry(e), entry=e["id"], excludes=e.get("surplus", False))
                        for e in known
                    ),
                    Option(OTHER, no if single else none),
                )  # fmt: skip
            case "twice":
                return Option(SAME, "É, exclua uma", excludes=True), Option(OTHER, "Não, são duas")
            case "expected":
                single = len(expected) == 1
                return (
                    *(
                        Option(
                            f"fixo:{e.fixo}:{e.month}",
                            yes if single else f"{e.name}, {e.day:%d/%m}",
                            New(e.kind, e.counterparty, e.categories, method, e.name),
                            previsto=e,
                        )
                        for e in expected
                    ),
                    Option(OTHER, no if single else "Nenhum destes"),
                )
            case "fatura":
                paid = "Pagamento da fatura"
                return (
                    *(
                        Option(f"fatura:{c.id}", c.name, moved(c.name, paid, cartao=c.id))
                        for c in self._cartoes
                    ),
                    Option("fatura:0", "Outro cartão" if self._cartoes else yes, moved("Cartão", paid)),
                    Option(OTHER, "Não foi fatura"),
                )  # fmt: skip
            case "cash":
                gives = moved("Dinheiro", "Depósito em dinheiro" if came_in else "Saque", "cash")
                return Option("cash", yes, gives), Option(OTHER, no)
            case "yield":
                # Only what was taken from a month in which nothing was left to take it from.
                categories = self._usual(bank) or tuple(c for c in self._numbers if normalize(c) == "contas")  # fmt: skip
                gives = New("expense", bank, categories, method, "Ajuste de rendimento")
                return (*((Option("yield", yes, gives),) if categories else ()), Option(OTHER, no))
        others = [conta for conta in self._contas if conta.id != one.conta]
        what = "Transferência entre contas"
        # The contraparte is where the money went.
        here = self._db.value("SELECT name FROM contas WHERE id = ?1", one.conta)
        return (
            *(
                Option(f"conta:{c.id}", c.name, moved(here if came_in else c.name, what, other=c.id))
                for c in others
            ),
            Option("conta:0", "Outra conta nossa", moved(here if came_in else party or "Outra conta", what)),
            Option(OTHER, "Não foi entre nossas contas"),
        )  # fmt: skip

    def _categorias(self, one: Waiting) -> tuple[tuple[Option, ...], tuple[Option, ...]]:
        """What it was for. -> the likeliest, and the others."""
        came_in, party = one.cents > 0, party_of(one)
        method = method_of(one)
        resembling = self._resembling(one, party)
        if party is None:
            return resembling, ()
        what = _bought(method, came_in, party)
        had = self._had(party)
        names = [row["name"] for row in self._store_categories]

        def rank(name: str) -> tuple[Any, ...]:
            paid_so = self._by_method.get((method, name), 0)
            return name not in had, normalize(name) == "outros", -paid_so, names.index(name)

        kind = "refund" if came_in else "expense"
        options = [
            Option(
                f"{'refund' if came_in else 'category'}:{self._numbers[name]}",
                _with_what(name, had.get(name), party),
                New(kind, party, (name,), method, had.get(name) or what),
            )
            for name in sorted(names, key=rank)
        ]
        if came_in and one.conta > 0:
            return (Option("income", "Receita", New("income", party, (), method, what)),), tuple(
                options
            )
        first = max(1, SHOWN - len(resembling))
        return (*resembling, *options[:first]), tuple(options[first:])

    def _resembling(self, one: Waiting, party: str | None) -> tuple[Option, ...]:
        """People that the casa knows whose name is in the words of the bank, and what those always are."""
        if one.counterparty is not None and normalize(one.counterparty) in self._known:
            return ()
        method = method_of(one)
        found = []
        for slug, uses in self._known.items():
            fitting = [
                use
                for use in uses
                if (use["kind"] == "expense") == (one.cents < 0)
                and (one.conta > 0 or use["kind"] in may_be_new(one.cents, one.conta))
            ]
            if len({use["kind"] for use in fitting}) != 1 or slug == normalize(party or ""):
                continue
            use, always = fitting[0], filing.usual([use["categories"] for use in fitting])
            if use["kind"] == "transfer" or (
                not always and (use["kind"] in FILED or len(fitting) > 1)
            ):
                continue
            if bankwords.resemble(one.text, use["party"]):
                gives = New(use["kind"], use["party"], always, method, use["description"])
                found.append(Option(f"party:{use['party_id']}", f"É {use['party']}", gives))
        return tuple(found[:2])

    # --- what may be meant ---------------------------------------------------------------------------------

    def _entries(self, one: Waiting) -> list[dict[str, Any]]:
        """The lançamentos it may be that nothing on an extrato is by now."""
        if one.parcela and one.cents < 0 and one.conta < 0:
            return self._bought(one)
        return self._db.rows(
            "SELECT t.id, t.amount_cents, t.occurred_on, p.name AS party FROM json_each(?1) j"
            " JOIN transactions t ON t.id = j.value AND t.status = 'confirmed'"
            f" JOIN counterparties p ON p.id = t.counterparty_id WHERE NOT EXISTS (SELECT 1 FROM {faturas.LISTED}"
            " WHERE c.transaction_id = t.id AND (m.cents < 0) = ?2) ORDER BY t.occurred_on, t.id",
            [number for number in one.may_be if number not in one.isnt],
            one.cents < 0,
        )

    def _bought(self, one: Waiting) -> list[dict[str, Any]]:
        """The purchases that a parcela may be of, with what each came to and the day it was made."""
        parcelas = InParcelas(self._store)
        it = Entered(one.movimento, one.day, one.cents, one.conta, one.called, one.isnt, one.month, one.parcela)  # fmt: skip
        found = {fit.entry: fit for fit in parcelas.fits(parcelas.line(it))}
        known = []
        for entry in self._store.entries([number for number in one.may_be if number in found]):
            fit = found[entry["id"]]
            its = fit.purchase
            known.append(
                {
                    "id": entry["id"],
                    "party": entry["counterparty"],
                    "amount_cents": sum(r.cents for r in its.there) if its else int(Decimal(entry["amount"]) * 100),
                    "occurred_on": its.begun if its else fit.day,
                    "surplus": bool(fit.surplus),
                }
            )  # fmt: skip
        return known

    def expected(self, one: Waiting) -> list[Previsto]:
        """The previstos it may be."""
        found = confirming.match(
            self._store,
            kind="income" if one.cents > 0 else "expense",
            cents=abs(one.cents),
            counterparty=party_of(one) or "",
            categories=one.draft.get("categories") or (),
            description=one.draft.get("description") or "",
            day=InParcelas(self._store).day(one),
        )
        return [found.surely] if found.surely else list(found.perhaps)

    # --- read once ------------------------------------------------------------------------------------------

    @cached_property
    def _contas(self) -> list[Any]:
        return Contas(self._store).all()

    @cached_property
    def _cartoes(self) -> list[Any]:
        return Cartoes(self._store).all()

    @cached_property
    def _store_categories(self) -> list[dict[str, Any]]:
        return self._store.categories()  # the most used first

    @cached_property
    def _numbers(self) -> dict[str, int]:
        return {row["name"]: row["id"] for row in self._store_categories}

    @cached_property
    def _by_method(self) -> dict[tuple[str, str], int]:
        """What is paid by Pix is seldom what is paid with the cartão."""
        rows = self._db.rows(
            "SELECT t.method, c.name, count(*) AS uses FROM transactions t"
            " JOIN transaction_categories x ON x.transaction_id = t.id JOIN categories c ON c.id = x.category_id"
            " WHERE t.status = 'confirmed' AND t.kind = 'expense' GROUP BY t.method, c.id"
        )
        return {(row["method"], row["name"]): row["uses"] for row in rows}

    @cached_property
    def _known(self) -> dict[str, list[dict[str, Any]]]:
        """Every contraparte, by slug: each kind and categorias it had, the latest first, with what the last of them was."""
        found: dict[str, list[dict[str, Any]]] = {}
        for row in self._db.rows(
            f"SELECT p.id AS party_id, p.name AS party, p.slug, t.kind, {filing.names()}, t.description,"
            " max(t.occurred_on) AS latest FROM transactions t JOIN counterparties p ON p.id = t.counterparty_id"
            " WHERE t.status = 'confirmed'"
            f" GROUP BY p.id, t.kind, {filing.key()} ORDER BY latest DESC"
        ):
            found.setdefault(row["slug"], []).append(dict(row))
        return found

    def _had(self, party: str) -> dict[str, str]:
        uses = self._known.get(normalize(party), ())
        return {name: use["description"] for use in uses if use["kind"] in FILED for name in use["categories"]}  # fmt: skip

    def _usual(self, party: str) -> tuple[str, ...]:
        uses = self._known.get(normalize(party), ())
        return next((filing.usual([use["categories"]]) for use in uses if use["kind"] in FILED and use["categories"]), ())  # fmt: skip


# --- in words -------------------------------------------------------------------------------------------------

# How it moved: one, and several.
_OUT = {
    "pix": ("Pix", "Pix"),
    "ted": ("TED", "TEDs"),
    "bank_transfer": ("Transferência", "transferências"),
    "debit_card": ("Compra no débito", "compras no débito"),
    "credit_card": ("Compra no crédito", "compras no crédito"),
    "boleto": ("Boleto", "boletos"),
    "direct_debit": ("Débito automático", "débitos automáticos"),
}
_IN = {name: _OUT[name] for name in ("pix", "ted", "bank_transfer")} | {
    "credit_card": ("Estorno", "estornos")
}
_AT_ONCE = 4  # movimentos named one by one


def _named(method: str, came_in: bool) -> tuple[str, str]:
    if came_in:
        return _IN.get(method, ("Entrada", "entradas"))
    return _OUT.get(method, ("Saída", "saídas"))


def _to(method: str, came_in: bool, party: str) -> str:
    at_a_shop = method in ("debit_card", "credit_card")
    return f"{'de' if came_in else 'em' if at_a_shop else 'para'} {party}"


def _bought(method: str, came_in: bool, party: str) -> str:
    """What a lançamento says it was when nobody said more than its categoria."""
    noun = {"Compra no débito": "Compra", "Compra no crédito": "Compra", "Saída": "Pagamento"}
    one = _named(method, came_in)[0]
    return f"{noun.get(one, one)} {_to(method, came_in, party)}"


def _day(day: date, today: date) -> str:
    return f"{day:%d/%m}" if abs((today - day).days) < 300 else f"{day:%d/%m/%Y}"


def _reais(cents: int) -> str:
    return f"R$ {fmt_cents(abs(cents))}"


def _listed(parts: Sequence[str]) -> str:
    return " e ".join([", ".join(parts[:-1]), parts[-1]] if len(parts) > 1 else parts)


def _happened(those: Sequence[Waiting], today: date) -> str:
    """ "3 Pix de R$ 80,00 para Ronalda, em 05/11, 12/11 e 19/11." """
    first, came_in = those[0], those[0].cents > 0
    method = method_of(first)
    one, several = _named(method, came_in)
    # Of money that only changed place the bank's words name nobody.
    party = party_of(first) if first.why in (*PLAIN, *ONE_EACH) else None
    whose = f" {_to(method, came_in, party)}" if party else ""
    if len(those) == 1 and first.parcela and not came_in:
        number, count = first.parcela
        return f"Parcela {number} de {count} de uma compra{whose}: {_reais(first.cents)}, em {_day(first.day, today)}."
    if len(those) == 1:
        return f"{one} de {_reais(first.cents)}{whose}, em {_day(first.day, today)}."
    said = f"{len(those)} {several}"
    days = [_day(each.day, today) for each in those]
    few = len(those) <= _AT_ONCE
    when = f"em {_listed(days)}" if few else f"de {days[0]} a {days[-1]}"
    if len({each.cents for each in those}) == 1:
        return f"{said} de {_reais(first.cents)}{whose}, {when}."
    total = f"{said}{whose}, {_reais(sum(each.cents for each in those))} ao todo"
    if not few:
        return f"{total}, {when}."
    each_one = [f"{_reais(each.cents)} em {day}" for each, day in zip(those, days, strict=True)]
    return f"{total}: {_listed(each_one)}."


def _of_what(those: Sequence[Waiting]) -> str:
    were = "Foi" if len(those) == 1 else "Foram"
    if party_of(those[0]) is None and those[0].conta < 0:
        return f"{were} onde, e de quê?"
    if party_of(those[0]) is None:
        return "Veio de quem, e por quê?" if those[0].cents > 0 else f"{were} para quem, e de quê?"
    return f"{were} de quê?"


def _numbers(rows: Sequence[Row]) -> tuple[str, bool]:
    first, last = rows[0].number, rows[-1].number
    return (f"{first}" if first == last else f"{first} a {last}"), first != last


def _those(one: Ahead) -> str:
    said, several = _numbers(one.rows)
    return f"{'parcelas' if several else 'parcela'} {said} de {one.purchase.party}"


def _of_those(one: Ahead) -> str:
    return f"{'das' if len(one.rows) > 1 else 'da'} {_those(one)}"


def _capital(said: str) -> str:
    return said[:1].upper() + said[1:]


def _entry(row: Any) -> str:
    return f"{row['party']}, {_reais(row['amount_cents'])}, {row['occurred_on']:%d/%m}"


def _with_what(category: str, description: str | None, party: str) -> str:
    """ "Faxina, em Casa": what a tap registers again, when it says more than the categoria."""
    if description is None or normalize(party) in normalize(description):
        return category
    if normalize(description) == normalize(category) or len(description) > 30:
        return category
    return f"{description}, em {category}"
