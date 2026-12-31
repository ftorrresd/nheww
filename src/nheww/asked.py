"""What people said in so many words. The model tells what somebody asks for, and may be wrong: it may take a wish for an
order, or give a limit that nobody said. So before something of the casa's is created or changed because somebody asked
for it (a cota, a fixo, a meta, a conta, a cartão, a relatório), the figures, days and hours the model gives are looked for here.

`Words` is made of what people wrote or spoke in a conversation, and the answers they gave in it (Store.said_by_people):
never of a file that came with it, nor of a memória.
"""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Iterable, Iterator

from .text import normalize, parse_amount

_UNITS = (
    "dois tres quatro cinco seis sete oito nove dez onze doze treze quatorze quinze dezesseis dezessete"
    " dezoito dezenove"
).split()
_TENS = "vinte trinta quarenta cinquenta sessenta setenta oitenta noventa".split()
_HUNDREDS = (
    "duzentos trezentos quatrocentos quinhentos seiscentos setecentos oitocentos novecentos".split()
)
_NUMBERS = (
    {word: at for at, word in enumerate(_UNITS, 2)}
    | {word: (at + 2) * 10 for at, word in enumerate(_TENS)}
    | {word: (at + 2) * 100 for at, word in enumerate(_HUNDREDS)}
    | {"catorze": 14, "cem": 100, "cento": 100, "duas": 2}
)
_WORD = re.compile(r"\d[\d.]*(?:,\d+)?|[a-z]+")
# How another amount is asked for without saying it.
_RELATIVE = re.compile(r"\b(dobr\w*|tripl\w*|metade|soma|mesm[oa]|igual)\b")
_SOME_DAY = re.compile(r"\b(primeiro|ultimo|fim|final(?! \d)|comeco|inicio|hoje|ontem|amanha)\b")

# From 0, as in relatorios.py.
_WEEKDAYS = "domingo segunda terca quarta quinta sexta sabado".split()
_ANY_WEEKDAY = "|".join(_WEEKDAYS)
_WEEKEND = re.compile(r"\bfi(m|ns) de semana\b")
# An hour without its number, or one that moves.
_SOME_HOUR = re.compile(
    r"\b(manha|tarde|noite|meio[ -]dia|meia[ -]noite|almoco|jantar|acord\w*|cedo|antes|depois)\b"
)
# "Todo domingo", "todas as noites", "cada mês", "aos sábados", "diário".
_AGAIN = re.compile(
    r"\btod[oa]s?\s+(?:[oa]s\s+)?(?:santo\s+|santa\s+)?"
    rf"(?:dias?|manhas?|tardes?|noites?|semanas?|mes|meses|fi(?:m|ns)|finais|comeco|inicio|primeir\w+|ultim\w+|\d+|{_ANY_WEEKDAY})\b"
    rf"|\bcada\b|\bsempre\b|\bvez(?:es)? (?:por|ao|na|no)\b|\b(?:{_ANY_WEEKDAY})s\b"
    r"|\b(?:diari|semana[li]|mensa[li])\w*"
)
# With the word "relatório", or as the answer to how often it comes, less than that says it: "de sexta", "no fim do mês", "por semana".
_OFTEN = re.compile(
    rf"\b(?:{_ANY_WEEKDAY})\b|\bdia \d|\bpor (?:dia|semana|mes)\b|\b(?:fim|final|comeco|inicio) d[eo] mes\b"
    r"|^\W*(?:n?[oa] |por )?(?:dia|semana|mes)\W*$",
    re.MULTILINE,
)
# "Todo mês pago 90 de academia", and what makes an order of it: "coloca nos fixos".
_HABIT = re.compile(r"\b(?:pag[oa]|pagamos|receb[oe]|recebemos|gast[oa]|gastamos)\b")
_ORDER = re.compile(
    r"\bnheww\b|\bfixos?\b|\b(?:coloc|poe|cri[ae]|cadastr|anot|registr|adicion|inclu|bot[ae]|quer|lembr|pode)\w*"
)
# "Tudo que já pagamos", "desde o começo".
_EVER = re.compile(
    r"\b(?:tud\w*|tod[oa]s?|inteir\w*|complet\w*|historico|ja|desde|sempre|nunca|ate (?:hoje|agora)|qualquer)\b"
)


def _digits(word: str) -> int | None:
    try:
        return int(parse_amount(word.rstrip(".")) * 100)
    except ValueError:  # nothing, or something like "3.4.5"
        return None


def _figures(text: str) -> Iterator[int]:
    """The numbers in a text, in cents: "1.234,56", "5 mil", "2,5 mil", "3 mil e 500", "oitocentos e cinquenta"."""
    so_far: int | None = None  # of a number that goes on, without its thousands
    thousands = 0
    for word in [*_WORD.findall(normalize(text)), ""]:
        number = _digits(word) if word[:1].isdigit() else None
        if number is not None:
            if so_far is not None:
                yield thousands + so_far
            if so_far != 0 or number >= 1000_00:  # it does not go on from "3 mil e"
                thousands = 0
            so_far = number
        elif word in ("mil", "k"):
            thousands, so_far = (so_far or 100) * 1000, 0
        elif word in _NUMBERS or (word == "um" and so_far):
            so_far = (so_far or 0) + _NUMBERS.get(word, 1) * 100
        elif word != "e" and so_far is not None:
            yield thousands + so_far
            so_far, thousands = None, 0


class Words:
    def __init__(self, said: str) -> None:
        self._said = normalize(said)
        self._figures = set(_figures(said))

    def amount(self, cents: int) -> bool:
        """Did somebody say this amount?"""
        return cents in self._figures

    def another(self) -> bool:
        """Did somebody say an amount, or how it is to change ("o dobro", "50 a mais")?"""
        return bool(self._figures) or bool(_RELATIVE.search(self._said))

    def day(self, day: int) -> bool:
        """Did somebody say this day of the month, or name it otherwise ("no fim do mês")?"""
        return day * 100 in self._figures or bool(_SOME_DAY.search(self._said))

    def any(self, names: Iterable[str]) -> bool:
        return any(map(self.has, names))

    def ending(self, digits: str) -> bool:
        """Did somebody say these last four of a card? Not when they are a part of a longer number."""
        alone = rf"(?<!\d)(?<!\d[.-])(?<!\d{{4}} ){digits}(?!\d|[.-]\d| \d{{4}})"
        return bool(re.search(alone, self._said))

    def weekday(self, day: int) -> bool:
        """Did somebody say this day of the week, from 0, a Sunday?"""
        return (
            _WEEKDAYS[day] in self._said
            or (day in (0, 6) and bool(_WEEKEND.search(self._said)))
            or bool(_SOME_DAY.search(self._said))
        )

    def hour(self, time: dt.time) -> bool:
        """Did somebody say this hour ("às 19", "às 7 da noite"), or about when ("de manhã")?"""
        said = {time.hour, time.hour % 12}
        if any(hour * 100 in self._figures for hour in said):
            return True
        one = time.hour % 12 == 1 and re.search(r"\buma\b", self._said)
        return bool(one or _SOME_HOUR.search(self._said))

    def again(self) -> bool:
        """Did somebody ask for something that comes again and again?"""
        return "relatorio" in self._said or bool(_AGAIN.search(self._said))

    def often(self) -> bool:
        """And did somebody say how often?"""
        return bool(_AGAIN.search(self._said) or _OFTEN.search(self._said))

    def habit(self) -> bool:
        """Do they only tell what they pay or receive, without asking for anything?"""
        return bool(_HABIT.search(self._said)) and not _ORDER.search(self._said)

    def ever(self) -> bool:
        """Did somebody ask for what there is of all time?"""
        return bool(_EVER.search(self._said))

    def has(self, name: str) -> bool:
        words = re.findall(r"[^\W_]+", normalize(name))
        return (
            bool(words)
            and f" {' '.join(words)} " in f" {' '.join(re.findall(r'[^\W_]+', self._said))} "
        )
