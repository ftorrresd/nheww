"""What can be known from the words of a bank alone, without a model: what it calls the other side (`called`), how
the money moved (`method`), and what is no purchase at all, however much it looks like one (`apart`).

The words are the ones that banks were seen to use, each in its own way. What is not among them is not taken for
anything: the model reads the rest, and where it cannot tell either, people are asked.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Literal

from .models import MAX_COUNTERPARTY
from .text import normalize

Apart = Literal["fatura", "cash", "invested", "yield", "ours"]

# What banks write around the name of the other side. Nobody is called by these alone.
_COMMON = frozenset(
    "pix ted doc tef transf transferencia transferencias enviado enviada enviados recebido recebida pelo pela por para de do da dos das"
    " no na em com e a o qr code qrcode qrs qri estatico dinamico pagamento pagamentos pagto pgto pag efetuado efetuada realizado realizada"
    " compra compras debito credito cred deb cartao cart visa elo maestro mastercard master nacional internacional via nupay automatico aut auto"
    " boleto titulo cobranca conta contas corrente c/c cc agencia ag banco bco estabelecimento valor lancamento rshop int ita"
    " ltda me mei eireli sa s/a cnpj cpf brasil bra br devolucao devolvido devolvida estorno reembolso eletron eletronico".split()
)
# What many are, and so says little of which one it is.
_TRADES = frozenset(
    "loja lojas farmacia drogaria padaria mercado supermercado super mercearia restaurante lanchonete bar cafe posto auto"
    " comercio servicos hotel clinica escola academia oficina".split()
)
_CPF = re.compile(r"[•*]{3}\.\d{3}\.\d{3}-[•*]{2}|\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}")
_DAY = re.compile(r"(?<!\d)\d{1,2}/\d{1,2}(/\d{2,4})?(?!\d)")
_HOUR = re.compile(r"(?<!\d)\d{1,2}(:|h)\d{2}(?!\d)")


def _words(text: str) -> list[str]:
    for pattern in (_CPF, _DAY, _HOUR):
        text = pattern.sub(" ", text)
    return re.findall(r"[a-z0-9]+", normalize(text))


def called(text: str) -> str:
    """The words without what is another one each time: days, hours, long numbers, a CPF. Two movimentos with the same one
    have the same other side. Empty when they name nobody ("PIX ENVIADO")."""
    words = [
        one for one in _words(text) if not any(char.isdigit() for char in one) or len(one) <= 3
    ]
    return " ".join(words) if any(_names(one) for one in words) else ""


_SMALL = frozenset("de do da dos das e".split())


def name(text: str) -> str | None:
    """Who is on the other side, by the bank's words alone, as people write a name: "Estrela do Norte" of "COMPRA CARTAO DEBITO
    05/11 ESTRELA DO NORTE LTDA". None when they name nobody. Banks part the name from the rest with " - "."""
    for pattern in (_CPF, _DAY, _HOUR):
        text = pattern.sub(" ", text)
    for part in text.split(" - "):
        words = re.findall(r"[^\W_]+(?:[&'.][^\W_]+)*", part)
        while words and not _names(normalize(words[0])):
            words.pop(0)
        while words and not _names(normalize(words[-1])):
            words.pop()
        if words and any(not word.isdigit() for word in words):
            return " ".join(
                low if n and (low := word.lower()) in _SMALL else word.capitalize()
                for n, word in enumerate(words)
            )[:MAX_COUNTERPARTY]
    return None


def _names(word: str) -> bool:
    return len(word) > 1 and not word.isdigit() and word not in _COMMON


def resemble(one: str, other: str) -> bool:
    """Do two names share a word that names somebody, and not only what they are ("Farmácia")?"""
    ours, theirs = (
        {word for word in _words(name) if len(word) >= 3 and _names(word) and word not in _TRADES}
        for name in (one, other)
    )
    return bool(ours & theirs)


def names(text: str, party: str) -> int:
    """How many words of the name of somebody the bank wrote, when it wrote all of those that name them; 0 when it did not."""
    there = set(_words(text))
    wanted = {word for word in _words(party) if len(word) >= 3 and _names(word)}
    return len(wanted) if wanted <= there and wanted - _TRADES else 0


# In this order: the first that is written there.
_METHODS = (
    ("boleto", r"boleto|cobranca|titulo"),
    (
        "debit_card",
        r"compra\b.*\b(debito|cartao|elo|visa|maestro)|(debito|cartao)\b.*\bcompra|debito de cartao|rshop|nupay",
    ),
    ("pix", r"pix"),
    ("ted", r"ted|tedsalario"),
    ("direct_debit", r"deb(ito)? (em )?(autom\w*|aut|conta)|tarifas?|tar|iof|juros|encargos"),
)


def method(text: str) -> str | None:
    """How the money moved, when the bank says it."""
    said = " ".join(_words(text))
    for name, pattern in _METHODS:
        if re.search(rf"\b({pattern})\b", said):
            return name
    return None


_APART: tuple[tuple[Apart, str], ...] = (
    ("yield", r"rendimentos?|rend pago|rentab\w*|rent inv|correcao poupanca|juros (sobre|de) (saldo|poupanca)|credito de juros"),
    ("fatura", r"(pagamento|pagto|pgto|pag|debito|deb)\b.*\bfatura|fatura (de |do )?cartao|gastos cartao de credito|(pagamento|pagto|pgto|pag) (de |do )?(cartao|cart)( de)? credito|picpay card"),
    ("invested", r"aplicac(ao|oes)|aplic|resgates?|resg|(dinheiro|valor) (guardado|reservado|retirado|resgatado)|(rdb|cdb|lci|lca|tesouro direto)|rende facil|contamax|invest facil"),
    ("cash", r"saques?|saq|(deposito|dep) (em )?(dinheiro|especie)"),
    ("ours", r"mobilepag tit|mesma titularidade|transf mma titularidade|entre contas( proprias)?"),
)  # fmt: skip


# What is taken from a yield. A bare IOF is of a limit that was used, or of a purchase abroad.
_TAX = (
    r"irrf|imposto (de )?renda( retido)?( na)?( fonte)?|"
    r"(ir|iof|imposto)\b.*\b(rend\w*|rentab\w*|aplic\w*|resg\w*|invest\w*|poupanca|rdb|cdb|contamax)|"
    r"(rend\w*|rentab\w*|aplic\w*|resg\w*|invest\w*|poupanca|rdb|cdb|contamax)\b.*\b(ir|iof|imposto)"
)


def taxed(text: str) -> bool:
    """Is it the tax on what a balance yields, on a line of its own?"""
    return re.search(rf"\b({_TAX})\b", " ".join(_words(text))) is not None


def apart(text: str, holders: Iterable[str]) -> Apart | None:
    """What it is, when it is none of what people buy or earn: money that only changed place, or that a balance yields.
    `holders`: in whose names the contas of the casa are. A bank may cut the name, so its beginning is enough."""
    words = _words(text)
    said = " ".join(words)
    if re.search(
        r"\b(tarifas?|tar|iof|multa)\b", said
    ):  # of a saque, say: that one is paid to the bank
        return None
    for what, pattern in _APART:
        if re.search(rf"\b({pattern})\b", said):
            return what
    return "ours" if any(_named(name, words) for name in holders) else None


def _named(holder: str, words: list[str]) -> bool:
    """Is the name there, from its first word on? Two words of it at least, the last perhaps cut."""
    name = _words(holder)
    if len(name) < 2:
        return False
    for start, word in enumerate(words):
        if word != name[0]:
            continue
        there = 1
        for ours, theirs in zip(name[1:], words[start + 1 :], strict=False):
            if ours == theirs:
                there += 1
                continue
            there += len(theirs) >= 3 and ours.startswith(theirs)
            break
        # What is between two names may be left out by the bank: the first and the last are enough.
        if there >= 2 or name[-1] in words[start + 1 : start + 5]:
            return True
    return False
