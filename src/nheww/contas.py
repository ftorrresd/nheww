"""Contas: the accounts the casa has at banks. Registered by hand, as the cartões are, each of which has the
one that pays it (cartoes.py).

A conta is **the same one** as another when the bank, the agência and the number are, however each of the
three is written: `same_number` does not mind zeros in front, dots, or a check digit that only one of the two
has. The bank is compared in banks.py. One without a number yet is the same as none.

**The principal conta** of a person is the one that counts when nobody says which (moved.py). It is the first conta
corrente that was theirs, until somebody chooses another. While they have a conta corrente they have one: when it is removed,
is not theirs or is no conta corrente any more, the oldest of the others takes its place. One of another kind is it only by
being chosen. Only people choose, and whoever does says which one they saw there, so that of two at once the second is told.

**What leaves the server.** nheww's model is shown the name, the bank, the owners and `ends`. The agência, the
whole number and the names of the holders are for the people: only the form of a conta gets the first two, and no
device keeps them.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Literal

from . import banks
from .conferencias import Conferencias
from .extrato import Extrato
from .models import Opens, User
from .store import Store
from .text import called, normalize

Kind = Literal["checking", "savings", "investment"]

# What each kind is called, and the words that say nothing of which one is meant.
_KINDS = {
    "checking": {"corrente"},
    "savings": {"poupanca"},
    "investment": {"investimento", "investimentos"},
}
_IDLE = set(
    "a o as os da do das dos de na no em e pra pro para minha meu conta contas banco".split()
)


class Gone(LookupError):
    """There is no such conta, or not any more."""


class Changed(Exception):
    """Somebody changed it since the person looked. Nothing was done."""


class PrincipalChanged(Exception):
    """The principal conta of this person is another one than whoever chose saw. Nothing was done."""

    def __init__(self, person: int) -> None:
        super().__init__(person)
        self.person = person


class NotTheirs(ValueError):
    """It was to be the principal one of somebody who is no owner of it."""


class NameTaken(ValueError):
    """Another conta has that name."""


class Registered(ValueError):
    """It is there already, by another name."""

    def __init__(self, name: str) -> None:
        super().__init__(name)
        self.name = name


class Pays(Exception):
    """It cannot be removed: it pays these cartões."""

    def __init__(self, cartoes: list[str]) -> None:
        super().__init__(cartoes)
        self.cartoes = cartoes


@dataclass(frozen=True)
class Given:
    """What a person says of one."""

    name: str
    bank: str
    kind: Kind
    owners: tuple[int, ...]  # people with a login, one at least
    agency: str = ""  # as they wrote it, and so the number; "": not said
    number: str = ""
    holders: tuple[str, ...] = ()  # as the bank writes them


@dataclass(frozen=True)
class Conta:
    id: int
    revision: int
    changed_by: str | None
    given: Given
    owners: tuple[User, ...]
    principal_of: tuple[User, ...] = ()  # some of the owners, or all, or none

    @property
    def name(self) -> str:
        return self.given.name

    @property
    def bank(self) -> str:
        return self.given.bank

    @property
    def ends(self) -> str | None:
        """The last four digits. None when that would be all of its number, or there is none."""
        plain = _plain(self.given.number)
        return plain[-4:].upper() if len(plain) > 4 else None


# The people whose principal conta became another by itself, each with the one it is now, if any.
Moved = list[tuple[User, Conta | None]]
# For whom a conta is to be the principal one, and which one was it as the person who chose saw it.
Chosen = Mapping[int, int | None]


def moved_said(moved: Moved, there: Sequence[Conta]) -> str | None:
    """ "A conta principal de Ana e Bruno agora é “Conta da casa”." Who has no conta at all any more knows that."""
    names: dict[str | None, list[str]] = {}
    for who, conta in moved:
        if conta or any(who in one.owners for one in there):
            names.setdefault(conta and conta.name, []).append(who.name)
    return (
        " ".join(
            f"A conta principal de {listed(whose)} agora é “{name}”."
            if name
            else f"{listed(whose)} {'ficou' if len(whose) == 1 else 'ficaram'} sem conta principal."
            for name, whose in names.items()
        )
        or None
    )


def listed(names: Sequence[str]) -> str:
    """ "Ana, Bruno e Caio" """
    *others, last = names
    return f"{', '.join(others)} e {last}" if others else last


def same_number(one: str, other: str) -> bool:
    """Of two agências, or two numbers, as written by two hands."""
    a, b = _plain(one), _plain(other)
    return a == b or a == _without_check_digit(other) or _without_check_digit(one) == b


def is_in(agency: str, number: str, their_agency: str, theirs: str) -> bool:
    """Is a conta the one a file names? Some banks write the agência and the number as one, with a bar, zeros or
    nothing in between, and leave out the check digit."""
    numbers = {_plain(number), _without_check_digit(number)} - {"", None}
    if not numbers or not theirs:
        return False
    if "/" in theirs:
        before, _, theirs = theirs.rpartition("/")
        their_agency = their_agency or before
    if same_number(number, theirs):
        return not (agency and their_agency) or same_number(agency, their_agency)
    agencies = {_plain(agency), _without_check_digit(agency)} - {"", None}
    whole = _plain(theirs)
    return any(
        whole.startswith(a) and whole.endswith(n) and not whole[len(a) : -len(n)].strip("0")
        for a in agencies
        for n in numbers
        if len(a) + len(n) <= len(whole)
    )


def _plain(number: str) -> str:
    return re.sub(r"[^0-9a-z]", "", number.casefold()).lstrip("0")


def _without_check_digit(number: str) -> str | None:
    """Only a dash tells that there is one."""
    before, dash, _ = number.rpartition("-")
    return _plain(before) or None if dash else None


class Contas:
    def __init__(self, store: Store) -> None:
        self._store, self._db = store, store.db

    def all(self) -> list[Conta]:
        """In the order they were registered, without the removed ones."""
        owners: dict[int, list[User]] = {}
        principal: dict[int, list[User]] = {}
        for row in self._db.rows(
            "SELECT o.conta_id, o.principal, u.id, u.name FROM conta_owners o JOIN users u ON u.id = o.user_id"
            " ORDER BY u.id"
        ):
            who = User(row["id"], row["name"])
            owners.setdefault(row["conta_id"], []).append(who)
            if row["principal"]:
                principal.setdefault(row["conta_id"], []).append(who)
        holders: dict[int, list[str]] = {}
        for row in self._db.rows("SELECT * FROM conta_holders ORDER BY place"):
            holders.setdefault(row["conta_id"], []).append(row["name"])
        return [
            Conta(
                row["id"],
                row["revision"],
                row["person"],
                Given(
                    row["name"],
                    row["bank"],
                    row["kind"],
                    tuple(one.id for one in owners[row["id"]]),
                    row["agency"],
                    row["number"],
                    tuple(holders.get(row["id"], ())),
                ),
                tuple(owners[row["id"]]),
                tuple(principal.get(row["id"], ())),
            )
            for row in self._db.rows(
                "SELECT c.*, u.name AS person FROM contas c LEFT JOIN users u ON u.id = c.changed_by"
                " WHERE c.removed_at IS NULL ORDER BY c.id"
            )
        ]

    def one(self, number: int) -> Conta:
        for conta in self.all():
            if conta.id == number:
                return conta
        raise Gone

    def meant(self, said: str, person: int | None = None) -> list[Conta]:
        """The ones that words may mean: by the name, by the bank, or by whose or what kind it is ("a
        poupança da Ana", "Banco Lua", "a principal"). When several do, it is the one of the `person`, if that is one alone; or,
        when the words say whose it is, the one that is of nobody else."""
        there, words = self.all(), normalize(said).split()
        if found := [one for one in there if normalize(one.name).split() == words]:
            return found
        telling = set(words) - _IDLE
        found = [
            one
            for one in there
            if banks.same(one.bank, said) or (telling and telling <= _words(one))
        ]
        named = {
            who.id
            for one in there
            for who in one.owners
            if normalize(who.name).split()[0] in telling
        }
        if "principal" in telling:  # of whoever was named, or of the person
            whose = named or {person}
            return [one for one in found if whose & {who.id for who in one.principal_of}]
        theirs = [
            one
            for one in found
            if (set(one.given.owners) == named if named else person in one.given.owners)
        ]
        return theirs if len(theirs) == 1 else found

    def of_extrato(self, extrato: Extrato) -> list[Conta]:
        """The ones it can be of: the same bank, and the same number, as far as each of the two says it."""
        return [
            one
            for one in self.of_bank(extrato)
            if is_in(one.given.agency, one.given.number, extrato.agency, extrato.number)
        ]

    def of_bank(self, extrato: Extrato) -> list[Conta]:
        return [
            one
            for one in self.all()
            if banks.has_code(one.bank, extrato.code)
            or (extrato.bank and banks.same(one.bank, extrato.bank))
        ]

    def pays(self, number: int) -> list[str]:
        """The names of the cartões whose fatura it pays."""
        return [
            row["name"]
            for row in self._db.rows(
                "SELECT name FROM cartoes WHERE conta_id = ?1 AND removed_at IS NULL ORDER BY id",
                number,
            )
        ]

    # --- what a person does to them --------------------------------------------------------------

    def add(self, given: Given, by: int, principal_of: Chosen | None = None) -> Conta:
        with self._db.transaction():
            self._free(given)
            chosen = self._chosen(given, principal_of)
            number = self._db.value(
                "INSERT INTO contas (name, slug, bank, agency, number, kind, changed_by)"
                " VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7) RETURNING id",
                *_columns(given),
                by,
            )
            self._write_people(number, given)
            self._settle_principal(number, chosen)
            self._log(by, "add_conta", number, given.name)
            return self.one(number)

    def change(
        self,
        number: int,
        revision: int,
        by: int,
        changes: dict[str, object],
        principal_of: Chosen | None = None,
    ) -> Moved:
        """`changes`: fields of Given."""
        with self._db.transaction():
            was = self._current(number, revision).given
            given = replace(was, **changes)  # type: ignore[arg-type]
            chosen, before = self._chosen(given, principal_of), self._principals()
            self._free(given, but=number)
            self._write_people(number, given)
            self._db.run(
                "UPDATE contas SET name = ?1, slug = ?2, bank = ?3, agency = ?4, number = ?5,"
                " kind = ?6, changed_by = ?7, revision = revision + 1 WHERE id = ?8",
                *_columns(given),
                by,
                number,
            )
            if (
                given.name != was.name
            ):  # by which what was said in the conversa is found (search.py)
                self._store.entries_changed("?1 IN (conta_id, to_conta_id)", number)
                Conferencias(self._store).renamed(number)
            if was.kind == "checking" and given.kind != "checking":
                self._no_principal(number)
            self._settle_principal(number, chosen)
            self._log(by, "change_conta", number, given.name)
            return self._moved(before, chosen)

    def remove(self, number: int, revision: int, by: int) -> Moved:
        """Whatever names it goes on doing so. Not while it pays a cartão: that raises Pays."""
        with self._db.transaction():
            was = self._current(number, revision)
            if pays := self.pays(number):
                raise Pays(pays)
            before = self._principals()
            who = self._db.value("SELECT name FROM users WHERE id = ?1", by)
            self._store.close_removals(
                Opens("conta", number), f"{who} removeu a {called('conta', was.name)}."
            )
            self._db.run(
                "UPDATE contas SET removed_at = now(), revision = revision + 1, changed_by = ?2"
                " WHERE id = ?1",
                number,
                by,
            )
            self._no_principal(number)
            self._settle_principal(number, [])
            self._log(by, "remove_conta", number, was.name)
            return self._moved(before, [])

    def _current(self, number: int, revision: int) -> Conta:
        found = self.one(number)
        if found.revision != revision:
            raise Changed
        return found

    def _free(self, given: Given, but: int | None = None) -> None:
        others = [one for one in self.all() if one.id != but]
        if any(normalize(one.name) == normalize(given.name) for one in others):
            raise NameTaken(given.name)
        for one in others:
            if (
                _plain(given.number)
                and banks.same(one.bank, given.bank)
                and same_number(one.given.agency, given.agency)
                and same_number(one.given.number, given.number)
            ):
                raise Registered(one.name)

    # --- the principal one of each person ---------------------------------------------------------

    def _principals(self) -> dict[User, int]:
        return {who: one.id for one in self.all() for who in one.principal_of}

    def _chosen(self, given: Given, principal_of: Chosen | None) -> list[int]:
        """The people for whom it was chosen, if they own it and the person saw what is there now."""
        now = {who.id: number for who, number in self._principals().items()}
        for person, seen in (principal_of or {}).items():
            if person not in given.owners:
                raise NotTheirs
            if now.get(person) != seen:
                raise PrincipalChanged(person)
        return list(principal_of or ())

    def _no_principal(self, number: int) -> None:
        self._db.run("UPDATE conta_owners SET principal = 0 WHERE conta_id = ?1", number)

    def _settle_principal(self, number: int, chosen: Sequence[int]) -> None:
        """`number` is it for the `chosen`, and the oldest conta corrente for everybody who has none."""
        for person in chosen:
            self._db.run("UPDATE conta_owners SET principal = 0 WHERE user_id = ?1", person)
            self._db.run(
                "UPDATE conta_owners SET principal = 1 WHERE conta_id = ?1 AND user_id = ?2",
                number,
                person,
            )
        self._db.run(
            "UPDATE conta_owners SET principal = 1 WHERE (conta_id, user_id) IN ("
            "SELECT min(c.id), o.user_id FROM conta_owners o JOIN contas c ON c.id = o.conta_id"
            " WHERE c.kind = 'checking' AND c.removed_at IS NULL"
            " AND o.user_id NOT IN (SELECT user_id FROM conta_owners WHERE principal)"
            " GROUP BY o.user_id)"
        )

    def _moved(self, before: Mapping[User, int], chosen: Sequence[int]) -> Moved:
        """Whoever had one and has another now, or none, without anybody having chosen that."""
        after = self._principals()
        there = {one.id: one for one in self.all()}
        return [
            (who, there.get(after.get(who, 0)))
            for who, was in before.items()
            if who.id not in chosen and after.get(who) != was
        ]

    def _write_people(self, number: int, given: Given) -> None:
        kept = ", ".join(str(int(person)) for person in given.owners)
        self._db.run(
            f"DELETE FROM conta_owners WHERE conta_id = ?1 AND user_id NOT IN ({kept})", number
        )
        self._db.run("DELETE FROM conta_holders WHERE conta_id = ?1", number)
        for person in set(given.owners):
            self._db.run(
                "INSERT INTO conta_owners (conta_id, user_id) VALUES (?1, ?2) ON CONFLICT DO NOTHING",
                number,
                person,
            )
        for place, name in enumerate(given.holders, 1):
            self._db.run(
                "INSERT INTO conta_holders (conta_id, place, name) VALUES (?1, ?2, ?3)",
                number,
                place,
                name,
            )

    def _log(self, by: int, what: str, number: int, name: str) -> None:
        """Without its numbers: they are in one place only."""
        self._store.log(None, by, what, {"conta": number, "name": name}, True, "in the app")


def says_nothing(said: str) -> bool:
    """ "A minha conta": of which one it is, these words do not tell."""
    return not set(normalize(said).split()) - _IDLE


def _words(one: Conta) -> set[str]:
    """What a conta may be called by. Of its number, only what the model is shown too."""
    texts = [one.name, one.bank, *(who.name for who in one.owners), one.ends or ""]
    principal = {"principal"} if one.principal_of else set()
    return set(normalize(" ".join(texts)).split()) | _KINDS[one.given.kind] | principal


def _columns(given: Given) -> Sequence[str]:
    return (given.name, normalize(given.name), given.bank, given.agency, given.number, given.kind)
