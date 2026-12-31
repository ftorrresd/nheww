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
COMMON = frozenset(
    "pix ted doc tef transf transferencia transferencias enviado enviada enviados recebido recebida pelo pela por para de do da dos das"
    " no na em com e a o qr code qrcode qrs qri estatico dinamico pagamento pagamentos pagto pgto pag efetuado efetuada realizado realizada"
    " compra compras debito credito cred deb cartao cart visa electron elo maestro mastercard master nacional internacional via nupay automatico aut auto"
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
# What some write before a name, in words that by themselves may be part of one.
_BEFORE = re.compile(r"^\s*(presta[cç][aã]o de servi[cç]os|ordem banc[aá]ria)\b", re.IGNORECASE)

# The brand of the card, where it would be the first word of a shop's name.
_MARK = re.compile(r"(?<=\bdeb )mc\b", re.IGNORECASE)


def words(text: str) -> list[str]:
    """In lower case, without accents, days, hours and the numbers of people and companies."""
    for pattern in (_CPF, _DAY, _HOUR, _BEFORE):
        text = pattern.sub(" ", text)
    return re.findall(r"[a-z0-9]+", normalize(text))


def called(text: str) -> str:
    """The words without what is another one each time: days, hours, long numbers, a CPF. Two movimentos with the same one
    have the same other side. Empty when they name nobody ("PIX ENVIADO")."""
    same = [one for one in words(text) if not any(char.isdigit() for char in one) or len(one) <= 3]
    return " ".join(same) if any(_names(one) for one in same) else ""


_SMALL = frozenset("de do da dos das e".split())


def name(text: str) -> str | None:
    """Who is on the other side, by the bank's words alone, as people write a name: "Estrela do Norte" of "COMPRA CARTAO DEBITO
    05/11 ESTRELA DO NORTE LTDA". None when they name nobody. Banks part the name from the rest with " - "."""
    for pattern in (_CPF, _DAY, _HOUR, _BEFORE, _MARK):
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
    return len(word) > 1 and not word.isdigit() and word not in COMMON


def resemble(one: str, other: str) -> bool:
    """Do two names share a word that names somebody, and not only what they are ("Farmácia")?"""
    ours, theirs = (
        {word for word in words(name) if len(word) >= 3 and _names(word) and word not in _TRADES}
        for name in (one, other)
    )
    return bool(ours & theirs)


def share_nothing(text: str, said: str) -> bool:
    """Does the bank name somebody, and people somebody else? Unlike `resemble`, any word they share counts: "padaria" is said of a PADARIA ESTRELA."""
    ours, theirs = (
        {one for one in words(each) if len(one) >= 3 and _names(one)} for each in (text, said)
    )
    return bool(ours and theirs) and not ours & theirs


def names(text: str, party: str) -> int:
    """How many words of the name of somebody the bank wrote, when it wrote all of those that name them; 0 when it did not."""
    there = set(words(text))
    wanted = {word for word in words(party) if len(word) >= 3 and _names(word)}
    return len(wanted) if wanted <= there and wanted - _TRADES else 0


# In this order: the first that is written there.
_METHODS = (
    # First: "Tarifa ... Cobrança referente a 11/2026" is no boleto.
    ("direct_debit", r"tarifas?|tar|iof|i o f"),
    ("boleto", r"boleto|cobranca|titulo"),
    (
        "debit_card",
        r"compra\b.*\b(debito|cartao|elo|visa|maestro)|(debito|cartao)\b.*\bcompra|debito de cartao|debito visa|visa electron|rshop|nupay",
    ),
    ("pix", r"pix"),
    ("ted", r"ted|tedsalario"),
    ("direct_debit", r"deb(ito)? (em )?(autom\w*|aut|conta)|juros|encargos"),
)


def method(text: str) -> str | None:
    """How the money moved, when the bank says it."""
    said = " ".join(words(text))
    for name, pattern in _METHODS:
        if re.search(rf"\b({pattern})\b", said):
            return name
    return None


_APART: tuple[tuple[Apart, str], ...] = (
    ("yield", r"rendimentos?|rend pago|rentab\w*|rent inv|correcao poupanca|juros (sobre|de) (saldo|poupanca)|credito de juros|remuneracao (de |da )?(aplicacao|aplic|poupanca|saldo|conta)"),
    ("fatura", r"(pagamento|pagto|pgto|pag|debito|deb)\b.*\bfatura|fatura (de |do )?cartao|gastos cartao de credito|(pagamento|pagto|pgto|pag) (de |do )?(cartao|cart)( de)? credito|picpay card"),
    ("invested", r"aplicac(ao|oes)|aplic|resgates?|resg|(dinheiro|valor) (guardado|reservado|retirado|resgatado)|(rdb|cdb|lci|lca|tesouro direto)|rende facil|contamax|invest facil|transf\w* (para |p |de |da |d )?(a )?poupanca"),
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
    return re.search(rf"\b({_TAX})\b", " ".join(words(text))) is not None


_SALARY = re.compile(
    r"\b(proventos?|salarios?|tedsalario|folha (de )?pag\w*|remuneracao|ordenado|pro labore)\b"
)


def salary(text: str) -> bool:
    """Does the bank call it a salary? It writes the name of whoever gets it, who has the conta."""
    return _SALARY.search(" ".join(words(text))) is not None


def of_company(text: str) -> bool:
    """Is there a CNPJ? What comes before it or after may be the name of a person all the same, whose company it is."""
    if re.search(r"\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}", text):
        return True
    return any(_is_cnpj(number) for number in re.findall(r"(?<!\d)\d{14}(?!\d)", text))


def _is_cnpj(number: str) -> bool:
    """By its last two digits. A CPF with zeros before it is as long."""
    if number.startswith("000"):
        return False
    for length in (12, 13):
        weights = [(length - 1 - place) % 8 + 2 for place in range(length)]
        rest = sum(int(n) * weight for n, weight in zip(number, weights, strict=False)) % 11
        if int(number[length]) != (0 if rest < 2 else 11 - rest):
            return False
    return True


def apart(text: str, holders: Iterable[str]) -> Apart | None:
    """What it is, when it is none of what people buy or earn: money that only changed place, or that a balance yields.
    `holders`: in whose names the contas of the casa are. A bank may cut the name, so its beginning is enough."""
    written = words(text)
    said = " ".join(written)
    if re.search(
        r"\b(tarifas?|tar|iof|multa)\b", said
    ):  # of a saque, say: that one is paid to the bank
        return None
    for what, pattern in _APART:
        if re.search(rf"\b({pattern})\b", said):
            return what
    if _SALARY.search(said):
        return None
    return "ours" if any(_named(name, written) for name in holders) else None


def is_cash(text: str, cents: int) -> bool:
    """Is it surely money taken out of a cash machine, or put in as cash? What the bank calls a saque begins with that word; a shop may
    have it in its name."""
    said = words(text)
    if method(text) == "debit_card":
        return False
    if cents > 0:
        return re.search(r"\b(deposito|dep) (em )?(dinheiro|especie)\b", " ".join(said)) is not None
    first = next((word for word in said if word not in COMMON and not word.isdigit()), "")
    return first in ("saque", "saques", "saq")


def _named(holder: str, written: list[str]) -> bool:
    """Is the name there, from its first word on? Two words of it at least, the last perhaps cut."""
    name = words(holder)
    if len(name) < 2:
        return False
    for start, word in enumerate(written):
        if word != name[0]:
            continue
        there, at = 1, 1
        for theirs in written[start + 1 :]:
            # Of what is in the middle a bank may write only the first letters, or nothing.
            found = [n for n in range(at, len(name)) if name[n].startswith(theirs)]
            if not found:
                break
            its = next((n for n in found if name[n] == theirs), found[0])
            there += name[its] == theirs or len(theirs) >= 3
            at = its + 1
        # What is between two names may be left out by the bank: the first and the last are enough.
        if there >= 2 or name[-1] in written[start + 1 : start + 5]:
            return True
    return False
