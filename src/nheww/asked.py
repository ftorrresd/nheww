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
_WORD = re.compile(r"\d[\d.]*(?:,\d+)?|[a-z]+|[,;:.!?()/]")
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
# "Todo domingo", "todas as noites", "cada mês", "aos sábados", "diário", "um relatório".
_AGAIN = re.compile(
    r"\btod[oa]s?\s+(?:[oa]s\s+)?(?:santo\s+|santa\s+)?"
    rf"(?:dias?|manhas?|tardes?|noites?|semanas?|mes|meses|fi(?:m|ns)|finais|comeco|inicio|primeir\w+|ultim\w+|\d+|{_ANY_WEEKDAY})\b"
    rf"|\bcada\b|\bsempre\b|\bvez(?:es)? (?:por|ao|na|no)\b|\b(?:{_ANY_WEEKDAY})s\b"
    r"|\b(?:diari|semana[li]|mensa[li])\w*|\brelatorios?\b"
)


def _digits(word: str) -> int | None:
    try:
        return int(parse_amount(word.rstrip(".")) * 100)
    except ValueError:  # nothing, or something like "3.4.5"
        return None


def _figures(text: str) -> Iterator[int]:
    """The numbers in a text, in cents: "1.234,56", "5 mil", "2,5 mil", "3 mil e 500", "oitocentos e cinquenta". Two that follow
    one another are two: "dia dez, oitocentos reais", and also without the comma."""
    so_far: int | None = None  # of a number that goes on, without its thousands
    thousands = 0
    below = 0  # only what is less than this goes on from it: after "oitocentos" a ten, after "vinte" a unit
    of_day = False  # it came after "dia", and has no thousands
    last = ""
    for word in [*_WORD.findall(normalize(text.replace("\n", " ; "))), ""]:
        number = _digits(word) if word[:1].isdigit() else None
        if number is None and (word in _NUMBERS or (word == "um" and (so_far or last == "dia"))):
            number = _NUMBERS.get(word, 1) * 100
        written = word[:1].isdigit()
        if number is not None:
            # "3 mil e 500" is one, and so is "cento e vinte".
            goes_on = so_far is not None and number < (below if so_far else 1000_00)
            if goes_on and not (written and so_far):
                so_far = (so_far or 0) + number
            else:
                if so_far is not None:
                    yield thousands + so_far
                thousands, so_far, of_day = 0, number, last in ("dia", "dias")
            below = 0 if written else 100_00 if number >= 100_00 else 10_00 if number >= 20_00 else 0  # fmt: skip
        elif word in ("mil", "k") and not (of_day and so_far):
            if thousands:
                yield thousands + (so_far or 0)
            thousands, so_far = (so_far or 100) * 1000, 0
        elif word != "e" and so_far is not None:
            yield thousands + so_far
            so_far, thousands = (0, 100_000) if word == "mil" else (None, 0)
            of_day = False
        if written and word.endswith(".") and so_far is not None:  # a sentence ends there
            yield thousands + so_far
            so_far, thousands = None, 0
        last = word


class Words:
    def __init__(self, said: str) -> None:
        self._said = normalize(said)
        # "Três mil, quinhentos reais" is one number or two, and nobody can tell.
        self._figures = {*_figures(said), *_figures(re.sub(r"(?i)\b(mil),", r"\1", said))}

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
        return bool(_AGAIN.search(self._said))

    def has(self, name: str) -> bool:
        words = re.findall(r"[^\W_]+", normalize(name))
        return (
            bool(words)
            and f" {' '.join(words)} " in f" {' '.join(re.findall(r'[^\W_]+', self._said))} "
        )
