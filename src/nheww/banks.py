"""The banks people in Brazil most often have, by the code each has at the Central Bank, with what they are
called. For the form of a conta to offer, and to know that "Nubank" and "Nu Pagamentos S.A." are the same
one. A bank that is not here is known by the name people gave it.

The codes are from the list of the Central Bank (ParticipantesSTR.csv, December 2026).
"""

from __future__ import annotations

import re

from .text import normalize

# The first name is the one people know it by.
BANKS = {
    "001": ("Banco do Brasil", "BB"),
    "033": ("Santander", "Santander Brasil"),
    "041": ("Banrisul", "Banco do Estado do Rio Grande do Sul"),
    "070": ("BRB", "Banco de Brasília", "BRB Banco de Brasília"),
    "077": ("Inter", "Banco Inter"),
    "085": ("Ailos", "Coopcentral Ailos"),
    "104": ("Caixa", "Caixa Econômica Federal", "Caixa Econômica", "CEF"),
    "208": ("BTG Pactual", "BTG"),
    "212": ("Original", "Banco Original"),
    "237": ("Bradesco", "Banco Bradesco"),
    "260": ("Nubank", "Nu Pagamentos", "Nu"),
    "290": ("PagBank", "PagSeguro", "PagSeguro Internet"),
    "318": ("BMG", "Banco BMG"),
    "323": ("Mercado Pago",),
    "336": ("C6 Bank", "C6"),
    "341": ("Itaú", "Itaú Unibanco"),
    "348": ("XP", "Banco XP", "XP Investimentos"),
    "380": ("PicPay",),
    "389": ("Mercantil", "Banco Mercantil do Brasil", "Mercantil do Brasil"),
    "422": ("Safra", "Banco Safra"),
    "536": ("Neon", "Neon Pagamentos"),
    "623": ("Pan", "Banco Pan"),
    "748": ("Sicredi", "Banco Cooperativo Sicredi"),
    "756": ("Sicoob", "Banco Cooperativo Sicoob"),
}
# Brands of one of these that people know as a bank of its own, by the code that their files have: its.
BRANDS = {"348": ("Rico", "Rico Investimentos", "Rico Corretora")}
# The broker of a bank may have another code than the bank itself.
BROKERS = {"102": "348"}
_ALL = (*BANKS.values(), *BRANDS.values())
NAMES = sorted((first for first, *_ in _ALL), key=normalize)


def of_code(code: str) -> tuple[str, ...]:
    """The banks that a file with this code may be of, by their first names: more than one when they share it,
    and none when it is not here. "0348" is 348."""
    plain = code.strip().lstrip("0").zfill(3)
    plain = BROKERS.get(plain, plain)
    return tuple(names[plain][0] for names in (BANKS, BRANDS) if plain in names)


def same(one: str, other: str) -> bool:
    return _key(one) == _key(other)


def has_code(name: str, code: str) -> bool:
    """Is it a bank with this code?"""
    return any(same(name, one) for one in of_code(code))


def known(name: str) -> str | None:
    """What people call the bank that a file calls so, or None when it is not here."""
    return next((names[0] for names in _ALL if any(same(name, one) for one in names)), None)


def is_one(name: str) -> bool:
    """Is this what a bank is called, and not only a name that somebody gave to something?"""
    return known(name) is not None or normalize(name).startswith(("banco ", "bco "))


def names_of(name: str) -> tuple[str, ...]:
    """All that people may call this bank by: "Banco Lua" and "lua"."""
    its = next((names for names in _ALL if any(same(name, one) for one in names)), ())
    return (name, _bare(name), *its)


def code_of(name: str) -> str:
    """The code that the files of this bank have, or "" when it is not here."""
    every = (*BANKS.items(), *BRANDS.items())
    return next((code for code, names in every if any(same(name, one) for one in names)), "")


def _key(name: str) -> str:
    """The name most people know a bank by, or its own without what is not always written."""
    bare = _bare(name)
    return _FIRST.get(bare, bare)


def _bare(name: str) -> str:
    """ "Banco Lua S.A." -> "lua" """
    words = re.sub(r"[^a-z0-9]+", " ", normalize(name).replace("s.a", "sa").replace("s/a", "sa"))
    bare = re.sub(r"^(banco|bco) | (sa|ip)\b", " ", f"{words} ".lstrip())
    return " ".join(bare.split()) or normalize(name)


_FIRST = {_bare(name): _bare(names[0]) for names in _ALL for name in names}
