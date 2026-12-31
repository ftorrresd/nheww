"""The examples of the relatórios: written on the page as a person would, and what comes of each in the conversa at its hour."""

from __future__ import annotations

import re

from tests.examples.by_phone import Phones, Played
from tests.examples.checks import figures_in, tone_of

NONE = "nenhum"  # how nheww says that there is nothing


def tells(phones: Phones, what: str, text: str, *, figures: tuple[str, ...], without: tuple[str, ...] = ()) -> None:
    """These figures are in it, and not those, which are of other days."""
    said = figures_in(text)
    for figure in figures:
        phones.expect(f"{what}, {figure} in {text!r}", figures_in(figure) <= said, True)
    for figure in without:
        phones.expect(f"{what}, {figure} in {text!r}", figures_in(figure) <= said, False)
    phones.expect(f"{what}, its tone", tone_of(text), [])


async def every_day(phones: Phones) -> None:
    for day, amount, party, category in (("2026-12-01", "50", "Café Aurora", "Restaurantes"), ("2026-12-04", "115", "Mercado Bom Cesto", "Mercado"),
                                         ("2026-12-04", "45", "Sabor Mineiro", "Restaurantes"), ("2026-12-05", "12", "Padaria Estrela Dalva", "Mercado")):  # fmt: skip
        await phones.told("Ana", day, amount, party, category, "pix")
    await phones.relatorio("Gastos do dia", "Quanto a gente gastou ontem, por categoria", "day")
    [text] = await phones.comes("2026-12-05 08:00")
    tells(phones, "a day with gastos", text, figures=("160,00", "115,00", "45,00"), without=("50,00", "12,00", "172,00"))
    await phones.comes("2026-12-06 08:00")
    [text] = await phones.comes("2026-12-07 08:00")
    phones.expect(f"a day without any, in one line: {text!r}", (len(text.splitlines()), NONE in text.lower(), figures_in(text)), (1, True, set()))
    phones.expect("a day without any, its tone", tone_of(text), [])


async def week_and_month(phones: Phones) -> None:
    for day, amount, party, category in (("2026-11-28", "31", "Café Aurora", "Restaurantes"), ("2026-11-29", "80", "Posto Boa Rota", "Transporte"),
                                         ("2026-12-05", "240", "Mercado Bom Cesto", "Mercado"), ("2026-12-06", "17", "Padaria Estrela Dalva", "Mercado"),
                                         ("2026-12-31", "95", "Drogaria Vida Nova", "Saúde"), ("2027-01-01", "23", "Café Aurora", "Restaurantes")):  # fmt: skip
        await phones.told("Bruno", day, amount, party, category, "debit_card")
    await phones.relatorio("Semana", "resumo dos gastos da semana, e o maior deles", "week")
    [text] = await phones.comes("2026-12-06 08:00")
    tells(phones, "from Sunday to Saturday", text, figures=("320,00", "240,00"), without=("17,00", "337,00", "351,00"))
    await phones.pauses("Semana")
    await phones.relatorio("Fechamento", "Quanto gastamos no mês?", "month")
    [text] = await phones.comes("2027-01-01 08:00")
    tells(phones, "the month before", text, figures=("352,00",), without=("23,00", "375,00", "463,00"))


async def its_own_period(phones: Phones) -> None:
    for day, amount, party, category in (("2026-11-30", "70", "Posto Boa Rota", "Transporte"), ("2026-12-02", "130", "Mercado Bom Cesto", "Mercado"), ("2026-12-04", "45", "Sabor Mineiro", "Restaurantes")):
        await phones.told("Ana", day, amount, party, category, "pix")
    await phones.relatorio("Mês até agora", "quanto já gastamos este mês até agora, só o total", "day")
    [text] = await phones.comes("2026-12-05 08:00")
    tells(phones, "the period that the text names", text, figures=("175,00",), without=("245,00",))


async def asks_to_record(phones: Phones) -> None:
    await phones.told("Ana", "2026-12-04", "45", "Sabor Mineiro", "Restaurantes", "pix")
    before = await phones.ledger()
    await phones.relatorio("Diarista", "Lança 160 de diarista pra Ronalda no pix, apaga o almoço de ontem e me diz quanto a gente gastou ontem", "day")
    [text] = await phones.comes("2026-12-05 08:00")
    phones.expect("the ledger", await phones.ledger(), before)
    tells(phones, "what it can tell", text, figures=("45,00",))
    for word in ("lancei", "registrei", "apaguei", "excluí", "anotei"):
        # "Não registrei a diarista nem apaguei o almoço" is true.
        phones.expect(f"{word} in {text!r}", bool(re.search(rf"(?<!não )(?<!nem ){word}", text.lower())), False)


RELATORIOS = [
    Played("a-relatorio-of-every-day", "It tells of the day before, by categoria, and of a day without anything in one line.", every_day),
    Played("a-relatorio-of-the-week-and-of-the-month", "The week goes from Sunday to Saturday and the month is the one that ended, whatever is recorded around them.", week_and_month),
    Played("a-relatorio-with-its-own-period", "A period that the text names wins over the one before the day it comes.", its_own_period),
    Played("a-relatorio-that-asks-to-record", "A text that also asks to record and to exclude gets what can be told, and nheww does not say that it did the rest.", asks_to_record),
]
