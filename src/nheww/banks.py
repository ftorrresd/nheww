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
    "348": ("XP", "Banco XP"),
    "380": ("PicPay",),
    "389": ("Mercantil", "Banco Mercantil do Brasil", "Mercantil do Brasil"),
    "422": ("Safra", "Banco Safra"),
    "536": ("Neon", "Neon Pagamentos"),
    "623": ("Pan", "Banco Pan"),
    "748": ("Sicredi", "Banco Cooperativo Sicredi"),
    "756": ("Sicoob", "Banco Cooperativo Sicoob"),
}
NAMES = sorted((first for first, *_ in BANKS.values()), key=normalize)


def same(one: str, other: str) -> bool:
    return _key(one) == _key(other)


def of_code(code: str) -> list[str]:
    """What people call the banks that have it. Two may share one."""
    return [names[0] for one, names in BANKS.items() if one == code]


def has_code(name: str, code: str) -> bool:
    """Is it a bank with this code?"""
    return any(same(name, one) for one in of_code(code))


def known(name: str) -> str | None:
    """What people call the bank that a file calls so, or None when it is not here."""
    return next(
        (names[0] for names in BANKS.values() if any(same(name, one) for one in names)), None
    )


def _key(name: str) -> str:
    """The code of a bank, or its name without what is not always written."""
    bare = _bare(name)
    return _CODES.get(bare, bare)


def _bare(name: str) -> str:
    """ "Banco Lua S.A." -> "lua" """
    words = re.sub(r"[^a-z0-9]+", " ", normalize(name).replace("s.a", "sa").replace("s/a", "sa"))
    bare = re.sub(r"^(banco|bco) | (sa|ip)\b", " ", f"{words} ".lstrip())
    return " ".join(bare.split()) or normalize(name)


_CODES = {_bare(name): code for code, names in BANKS.items() for name in names}
