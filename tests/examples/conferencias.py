"""The examples of the conferência: invented extratos and faturas, in the forms that banks use, through the real model and to the figures of the Painel.
What the bank has is said once (`Line`), and each form is written out of it, so what should come of it is known to the cent."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from tests.examples.by_phone import Phones, Played
from tests.extratos import ofx
from tests.pdfs import pdf


def reais(cents: int) -> str:
    """As the app shows it: "1.234,56"."""
    whole, rest = divmod(abs(cents), 100)
    return f"{'-' if cents < 0 else ''}{whole:,}".replace(",", ".") + f",{rest:02}"


@dataclass(frozen=True)
class Line:
    """A movimento, as a bank has it: `day` of November 2026, `cents` below zero when it went out."""

    day: int
    cents: int
    words: str
    more: str = ""  # what some banks write on the line below


# --- the month of the whole casa ---------------------------------------------------------------------------------------------------

# Ana's conta, as Nubank writes it.
HERS = [
    Line(5, -2450, "Compra no débito - PADARIA ESTRELA DALVA"),
    Line(6, 520000, "Transferência Recebida - HORIZONTE AZUL TECNOLOGIA LTDA - 11.222.333/0001-81 - BANCO LUA S.A. (0999) Agência: 1 Conta: 5566-7"),
    Line(11, -78000, "Transferência enviada pelo Pix - ESCOLA GIRASSOL LTDA - 11.444.777/0001-61 - BANCO SOL S.A. (0888) Agência: 22 Conta: 9988-1"),
    Line(12, 50000, "Transferência recebida pelo Pix - BRUNO MEDEIROS LIMA - •••.123.456-•• - BCO DO BRASIL S.A. (0001) Agência: 1234 Conta: 12345-6"),
    Line(14, -31248, "Compra no débito - MERCADO BOM CESTO"),
    Line(18, -8990, "Compra no débito - FARMACIA BOA HORA"),
    Line(20, -100000, "Aplicação RDB"),
    Line(23, -800, "Compra no débito - CAFE AURORA"),
    Line(23, -800, "Compra no débito - CAFE AURORA"),
    Line(28, -64000, "Pagamento de boleto efetuado - CONDOMINIO JARDIM AZUL"),
]
# Bruno's, at Banco do Brasil: what happens on a Saturday is entered on Monday, and what is left each day goes into Rende Fácil.
HIS = [
    Line(5, 650000, "Proventos TED", "999 3739 00012345678909 BRUNO MEDEIROS L"),
    Line(5, -240000, "Pix - Enviado", "05/11 09:12 IMOBILIARIA SOL LTDA"),
    Line(5, -120826, "Pagto cartão crédito", "OUROCARD VISA"),
    Line(6, -18000, "Compra com Cartão", "06/11 19:02 POSTO BOA ROTA"),
    Line(9, -9650, "Compra com Cartão", "07/11 12:40 SABOR MINEIRO"),
    Line(10, -21437, "Pagamento de Boleto", "ENERGIA DO VALE SA"),
    Line(12, -50000, "Pix - Enviado", "12/11 10:01 ANA T SOUZA"),
    Line(16, -30000, "Saque no TAA", "16/11 17:55 AG CENTRO"),
    Line(17, -15000, "Pix - Enviado", "17/11 08:30 RONALDA PEREIRA"),
    Line(24, -15000, "Pix - Enviado", "24/11 08:31 RONALDA PEREIRA"),
    Line(25, -3490, "Tarifa Pacote de Serviços", "Cobrança referente a 11/2026"),
    Line(27, -6320, "Compra com Cartão", "27/11 18:20 DROGARIA VIDA NOVA"),
]


def with_rende_facil(lines: Sequence[Line]) -> list[Line]:
    """What is left at the end of a day goes in, and what is missing comes out."""
    out: list[Line] = []
    for day in dict.fromkeys(one.day for one in lines):
        those = [one for one in lines if one.day == day]
        out += [*those, Line(day, -sum(one.cents for one in those), "BB Rende Fácil", "Rende Facil")]
    return out


def bb(lines: Sequence[Line]) -> bytes:
    """The extrato of a conta at Banco do Brasil, as a PDF: C or D after the amount, and who it was with on the line below."""
    rows = [
        "Extrato de Conta Corrente", "Cliente: BRUNO MEDEIROS LIMA", "Agência: 1234-5 Conta corrente: 12345-6", "Período do extrato: 11/2026", "",
        "Dt. balancete Dt. movimento Ag. origem Lote Histórico Documento Valor R$ Saldo", "30/10/2026 0000 00000 Saldo Anterior 0,00 C",
    ]
    for number, one in enumerate(lines, start=1):
        rows += [f"{one.day:02}/11/2026 0000 13105 {one.words} {552300 + number} {reais(abs(one.cents))} {'C' if one.cents > 0 else 'D'}", *([one.more] if one.more else [])]
    rows += ["30/11/2026 0000 00000 S A L D O 0,00 C", "", "Transação efetuada com sucesso por: BRUNO MEDEIROS LIMA.", "Serviço de Atendimento ao Consumidor - SAC", "Ouvidoria"]
    return pdf([rows[n : n + 60] for n in range(0, len(rows), 60)])


@dataclass(frozen=True)
class Block:
    """What was bought with one card of a fatura, by the headings that the bank gives it."""

    heading: str  # "Bruno M Lima (Cartão 1234)"
    groups: dict[str, list[str]]  # "08/11 SABOR MINEIRO BELO HORIZONTE BR R$ 112,00"


def in_cents(row: str) -> int:
    """What a line of a fatura charges."""
    said = row.rpartition("R$ ")[2]
    return int(said.replace(".", "").replace(",", "")) if "R$ " in row and "Cotação" not in row else 0


def ourocard(before: str, paid: str, blocks: Iterable[Block], due: str = "05/12/2026", closed: str = "28/11/2026") -> bytes:
    """A fatura as Banco do Brasil makes it: each card by itself, and its purchases by what they were for, not by day."""
    blocks = list(blocks)
    rows, total = [], in_cents(before)
    for n, block in enumerate(blocks):
        its = [before, paid] if n == 0 else []
        rows += [block.heading, "Data Descrição País Valor", *([before, "Pagamentos/Créditos", paid] if n == 0 else [])]
        for group, lines in block.groups.items():
            rows += [group, *lines]
            its += lines
        subtotal = sum(map(in_cents, its))
        rows += [f"Subtotal R$ {reais(subtotal)}"]
        total += subtotal if n else subtotal - in_cents(before)
    head = [
        "OUROCARD VISA INFINITE", "Bruno M Lima", "Vencimento", due, "Total da fatura", f"R$ {reais(total)}", "Pagamento mínimo", f"R$ {reais(total * 15 // 100)}",
        "Limite total R$ 20.000,00", f"Fatura fechada em {closed}", "Fechamento da próxima fatura 28/12/2026", "Lançamentos nesta fatura",
    ]
    rows = [*head, *rows, f"Total da Fatura R$ {reais(total)}", "Opções de parcelamento", "12x com entrada de R$ 95,10 e juros de 9,90% a.m.", "Central de Atendimento"]
    return pdf([rows[n : n + 70] for n in range(0, len(rows), 70)])


FATURA = ourocard(
    "SALDO FATURA ANTERIOR BR R$ 1.208,26",
    "05/11 PGTO DEBITO CONTA 1234 000012345 200 BR R$ -1.208,26",
    [
        Block("Bruno M Lima (Cartão 1234)", {
            "Restaurantes": ["14/11 CANTINA DO VALE BELO HORIZONTE BR R$ 84,30", "08/11 SABOR MINEIRO BELO HORIZONTE BR R$ 112,00"],
            "Serviços": ["10/11 STREAMING LUA SAO PAULO BR R$ 39,90"],
            "Viagens": ["18/11 CLOUDNOTES APP DUBLIN IE R$ 52,00", "*** 10,00 DOLAR AMERICANO", "Cotação do Dólar de 18/11: R$ 5,2000"],
            "Compras parceladas": ["12/09 MOVEIS CASA NOVA PARC 03/10 BELO HORIZONTE BR R$ 300,00"],
            "Outros lançamentos": ["19/11 IOF - COMPRA NO EXTERIOR R$ 1,82"],
        }),
        Block("Ana T Souza (Cartão 5678)", {
            "Saúde": ["09/11 DROGARIA VIDA NOVA BELO HORIZONTE BR R$ 45,60"],
            "Educação": ["16/11 LIVRARIA PAGINA CLARA BELO HORIZONTE BR R$ 79,90"],
            "Supermercados": ["22/11 MERCADO BOM CESTO BELO HORIZONTE BR R$ 240,75", "25/11 PADARIA ESTRELA DALVA BELO HORIZONTE BR R$ 12,00", "25/11 PADARIA ESTRELA DALVA BELO HORIZONTE BR R$ 12,00"],
            "Pagamentos/Créditos": ["21/11 ESTORNO LIVRARIA PAGINA CLARA BR R$ -79,90"],
        }),
    ],
)  # fmt: skip


async def the_casa(phones: Phones) -> None:
    await phones.conta("Nubank da Ana", "Nubank", "0001", "1234567-8", "Ana", "Ana Torres Souza")
    his = await phones.conta("BB do Bruno", "Banco do Brasil", "1234-5", "12345-6", "Bruno", "Bruno Medeiros Lima")
    await phones.cartao("Ourocard", his, 28, 5, Bruno="1234", Ana="5678")


async def a_month(phones: Phones) -> None:
    await the_casa(phones)
    await phones.fixo("Aluguel", "Imobiliária Sol", "Casa", 5, "2.400,00", "2026-11")
    await phones.told("Ana", "2026-11-05", "24.50", "Padaria Estrela Dalva", "Mercado", "debit_card", "Pão")
    await phones.told("Ana", "2026-11-14", "300", "Mercado Bom Cesto", "Mercado", "debit_card", "Compras da semana")  # it was 312,48
    await phones.told("Ana", "2026-11-23", "8", "Café Aurora", "Restaurantes", "debit_card", "Café")  # the first of two
    await phones.told("Bruno", "2026-11-06", "180", "Posto Boa Rota", "Transporte", "debit_card", "Gasolina")
    await phones.told("Bruno", "2026-11-07", "95", "Sabor Mineiro", "Restaurantes", "debit_card", "Almoço")  # 96,50, entered on Monday
    await phones.told("Bruno", "2026-11-08", "110", "Sabor Mineiro", "Restaurantes", "credit_card", "Jantar")  # 112,00
    await phones.told("Ana", "2026-11-16", "79.90", "Livraria Página Clara", "Educação", "credit_card", "Livro")
    await phones.told("Ana", "2026-11-13", "120", "Loja do Brinquedo", "Diversão com a criança", "pix", "Presente")  # on no extrato
    await phones.told("Bruno", "2026-11-17", "40", "Feira", "Mercado", "cash", "Frutas")  # nor is this, and no bank can know
    before = await phones.painel("2026-11")

    await phones.sends("Ana", ofx(*((f"{one.day:02}", f"{one.cents / 100:.2f}", one.words) for one in HERS), closing=3000), "NU_12345678_01NOV2026_30NOV2026.ofx")
    await phones.sends("Bruno", bb(with_rende_facil(HIS)), "extrato.pdf", "extrato de novembro")
    given = await phones.sends("Bruno", FATURA, "fatura.pdf", "e a fatura do cartão")
    phones.expect("extratos read, and their sums", [(one["conta"], one["count"], one["off"], len(one["missed"])) for one in given["extratos"]], [
        ("Nubank da Ana", 10, None, 0), ("BB do Bruno", 22, "0,00", 0), ("Ourocard", 13, "0,00", 0),
    ])  # fmt: skip
    page = await phones.begins()

    # Only a person knows what Ronalda was paid for: once, for the two.
    asked = [(one["said"].partition(". ")[0], one["count"]) for one in page["questions"]]
    phones.expect_same("questions", asked, [("2 Pix de R$ 150,00 para Ronalda Pereira, em 17/11 e 24/11", 2)])
    phones.expect("faturas asked for", [one["month"] for one in page["conferencia"]["missing"]], ["2026-10"])
    if asked and "Ronalda" in asked[0][0]:  # an answer is about the first one
        await phones.writes("Bruno", "foi a faxina")
    page = await phones.page()  # what no extrato has comes last
    phones.expect("not on the extrato", [one["entry"]["counterparty"] for one in page["absent"]], ["Loja do Brinquedo"])
    for one in page["absent"]:
        await phones.excludes("Ana", one)
    phones.expect("the end", (await phones.conferencia())["step"], "finished")

    ledger = await phones.ledger()
    in_november = [one for one in ledger if one["day"][:7] == "2026-11" and not (one["description"] in ("Aplicação", "Resgate") and one["person"] == "Bruno")]
    phones.expect_same("November", [" ".join((one["day"][-2:], one["person"], one["kind"], reais(one["cents"]), one["category"] or "-")) for one in in_november], [
        "05 Ana expense 24,50 Mercado", "06 Ana income 5.200,00 -", "11 Ana expense 780,00 Educação", "14 Ana expense 312,48 Mercado", "18 Ana expense 89,90 Saúde",
        "20 Ana transfer 1.000,00 -", "23 Ana expense 8,00 Restaurantes", "23 Ana expense 8,00 Restaurantes", "28 Ana expense 640,00 Casa",
        "05 Bruno income 6.500,00 -", "05 Bruno expense 2.400,00 Casa", "05 Bruno transfer 1.208,26 -", "06 Bruno expense 180,00 Transporte", "07 Bruno expense 96,50 Restaurantes",
        "10 Bruno expense 214,37 Contas", "12 Bruno transfer 500,00 -", "16 Bruno transfer 300,00 -", "17 Bruno expense 40,00 Mercado",
        "17 Bruno expense 150,00 Casa", "24 Bruno expense 150,00 Casa", "25 Bruno expense 34,90 Contas", "27 Bruno expense 63,20 Saúde",
        "08 Bruno expense 112,00 Restaurantes", "10 Bruno expense 39,90 Assinaturas", "12 Bruno expense 300,00 Casa", "14 Bruno expense 84,30 Restaurantes",
        "18 Bruno expense 52,00 Assinaturas", "19 Bruno expense 1,82 Contas",
        "09 Ana expense 45,60 Saúde", "16 Ana expense 79,90 Educação", "21 Ana refund 79,90 Educação", "22 Ana expense 240,75 Mercado",
        "25 Ana expense 12,00 Mercado", "25 Ana expense 12,00 Mercado",
    ])  # fmt: skip
    phones.expect("days that went into Rende Fácil or came out", sum(one["day"][:7] == "2026-11" for one in ledger) - len(in_november), 10)
    phones.expect("parcelas to come", [(one["day"], one["cents"]) for one in ledger if one["day"] > "2026-12"], [(f"{2026 + n // 12}-{n % 12 + 1:02}-12", 30000) for n in range(11, 18)])
    phones.expect("the Painel", await phones.painel("2026-11"), {
        "receitas": "11.700,00", "gastos": "6.092,22", "Casa": "3.640,00", "Educação": "780,00", "Mercado": "641,73", "Restaurantes": "308,80",
        "Contas": "251,09", "Saúde": "198,70", "Transporte": "180,00", "Assinaturas": "91,90",
    })  # fmt: skip
    phones.expect("what is owed in December", (await phones.painel("2026-12"))["gastos"], "300,00")
    await phones.undoes("Ana")
    phones.expect("the Painel, once undone", await phones.painel("2026-11"), before)


# --- the forms that an extrato comes in ----------------------------------------------------------------------------------------------

ONE_OF_EACH = [
    Line(3, 520000, "TED RECEBIDA HORIZONTE AZUL TECNOLOGIA"),
    Line(4, -4590, "COMPRA CARTAO SABOR MINEIRO 03/11"),  # the day in the words is another one
    Line(5, -240000, "PIX ENVIADO", "DES: IMOBILIARIA SOL 05/11"),
    Line(9, -800, "COMPRA CARTAO CAFE AURORA"),
    Line(9, -800, "COMPRA CARTAO CAFE AURORA"),
    Line(10, 15000, "PIX RECEBIDO", "REM: BRUNO LIMA 10/11"),
    Line(12, -123456, "PAGTO ELETRON COBRANCA", "ESCOLA GIRASSOL"),
    Line(16, -3490, "TARIFA PACOTE SERVICOS"),
    Line(17, 4590, "ESTORNO COMPRA CARTAO SABOR MINEIRO"),
    Line(20, -50000, "APLICACAO CONTAMAX"),
    Line(24, 7, "RENDIMENTO LIQUIDO DE CONTAMAX"),
    Line(30, -9990, "SALDO PAGAMENTO CURSO DE INGLES"),  # begins like a balance, and is none
]
OPENING = 100000


def with_balance(lines: Sequence[Line]) -> list[tuple[Line, int]]:
    out, left = [], OPENING
    for one in lines:
        left += one.cents
        out.append((one, left))
    return out


def one_column(lines: Sequence[Line]) -> str:
    """A CSV with one column of amounts, whose minus is money out, under a few lines about the conta."""
    rows = [f"{one.day:02}/11/2026;{f'{one.words} {one.more}'.strip()};{reais(one.cents)};{reais(left)}" for one, left in with_balance(lines)]
    head = ["Extrato Conta Corrente", "Conta ;1111-1", "Período ;01/11/2026 a 30/11/2026", f"Saldo: ;{reais(with_balance(lines)[-1][1])}", "", "Data Lançamento;Descrição;Valor;Saldo"]
    return "\n".join([*head, *rows])


def two_columns(lines: Sequence[Line]) -> str:
    """A CSV with what came in and what went out apart, who it was with on a row of its own, a total, and what is still to come under it."""
    rows = []
    for number, (one, left) in enumerate(with_balance(lines), start=1614247):
        came, went = (reais(one.cents), "") if one.cents > 0 else ("", reais(one.cents))
        rows += [f'{one.day:02}/11/26;{one.words};{number};"{came}";"{went}";"{reais(left)}"', *([f";{one.more};;;;"] if one.more else [])]
    came, went = sum(one.cents for one in lines if one.cents > 0), sum(one.cents for one in lines if one.cents < 0)
    return "\n".join([
        "Extrato de: Ag: 22 | Conta: 2222-2", "Data;Histórico;Docto.;Crédito (R$);Débito (R$);Saldo (R$)", f'30/10/26;SALDO ANTERIOR;;;;"{reais(OPENING)}"', *rows,
        f';Total;;"{reais(came)}";"{reais(went)}";"{reais(OPENING + came + went)}"', "", "Lançamentos Futuros", '05/12/26;PIX AGENDADO;1614999;;"-2.400,00";',
    ])  # fmt: skip


def out_of_order(lines: Sequence[Line]) -> bytes:
    """A PDF whose text comes in the order of the file and not of the page: the amount and the balance first, then the words, then the day. Only C and D
    say which way, and a balance stands under every day."""
    rows = ["Saldo Valor Histórico Data", f"{reais(OPENING)} C SALDO ANTERIOR 30/10/2026"]
    after = with_balance(lines)
    for n, (one, left) in enumerate(after):
        rows += [f"{reais(left)} C {reais(abs(one.cents))} {'C' if one.cents > 0 else 'D'} {one.words} {one.day:02}/11/2026", *([one.more] if one.more else [])]
        if n + 1 == len(after) or after[n + 1][0].day != one.day:
            rows.append(f"{reais(left)} C SALDO DIA {one.day:02}/11/2026")
    return pdf([["Período de 01/11/2026 a 30/11/2026", "Extrato por período", "Cliente ANA TORRES SOUZA", "Conta 3333 | 001 | 00003333-3", *rows[:20]], [*rows[20:], "Página 2 de 2", "Alô Banco 0800 000 0000"]])


async def every_form(phones: Phones) -> None:
    """Read only: what is made of it is in the other examples."""
    ofx_of = [(f"{one.day:02}", f"{one.cents / 100:.2f}".replace(".", ","), f"{one.words} {one.more}".strip()) for one in ONE_OF_EACH]
    forms: list[tuple[str, str, str, bytes | str]] = [
        ("1111-1", "", "Extrato-01-11-2026-a-30-11-2026.csv", one_column(ONE_OF_EACH)), ("2222-2", "22", "Bradesco_30112026.csv", two_columns(ONE_OF_EACH)),
        ("3333-3", "3333", "extrato.pdf", out_of_order(ONE_OF_EACH)), ("4444-4", "", "extrato.ofx", ofx(*ofx_of, bank="033", org="SANTANDER", agency="", number="4444-4")),
    ]  # fmt: skip
    for number, agency, _, _ in forms:
        await phones.conta(f"Conta {number}", {"1111-1": "Inter", "2222-2": "Bradesco", "3333-3": "Caixa", "4444-4": "Santander"}[number], agency, number, "Ana", "Ana Torres Souza")
    for number, _, name, data in forms:
        await phones.sends("Ana", data, name, "segue o extrato" if number == "1111-1" else "")
        page = await phones.page()
        mine = [one for one in page["movimentos"] if one["conta"] == f"Conta {number}"]
        phones.expect_same(f"{name}, line by line", [(int(one["date"][-2:]), one["way"], one["amount"]) for one in mine], [
            (one.day, "in" if one.cents > 0 else "out", reais(abs(one.cents))) for one in ONE_OF_EACH
        ])  # fmt: skip
        extrato = page["conferencia"]["extratos"][-1] if mine else {}
        first = {"2222-2": "2026-11-03", "3333-3": extrato.get("first")}.get(number, "2026-11-01")  # one says no period, and one has a balance of the day before it
        phones.expect(f"{name}, the sum and the days", (extrato.get("off"), extrato.get("first"), extrato.get("last")), (None if name.endswith("ofx") else "0,00", first, "2026-11-30"))


# --- the forms that a fatura comes in ---------------------------------------------------------------------------------------------------

SHOPS = ["SABOR MINEIRO", "CAFE AURORA", "PADARIA ESTRELA DALVA", "MERCADO BOM CESTO", "DROGARIA VIDA NOVA", "POSTO BOA ROTA", "LIVRARIA PAGINA CLARA", "PET SHOP PATA LEVE"]


def a_long_one() -> tuple[bytes, list[tuple[str, str, str, str | None]]]:
    """150 charges on two cards, in 240 lines: by what they were for and so with the days up and down, parcelas of long ago, purchases abroad with two lines
    under each, the anuidade and its discount, and a credit without a word for it. -> the file, and (day, way, amount, digits) of each."""
    truth: list[tuple[str, str, str, str | None]] = [("2026-11-05", "in", "1.208,26", "1234")]
    blocks = []
    for card, (whose, digits) in enumerate((("Bruno M Lima", "1234"), ("Ana T Souza", "5678"))):
        groups: dict[str, list[str]] = {}

        def charge(group: str, day: str, words: str, cents: int, *under: str, digits: str = digits, groups: dict[str, list[str]] = groups) -> None:
            groups.setdefault(group, []).extend([f"{day[8:]}/{day[5:7]} {words} BR R$ {reais(cents)}", *under])
            truth.append((day, "in" if cents < 0 else "out", reais(abs(cents)), digits))

        for n in range(52):
            group = ("Restaurantes", "Supermercados", "Serviços", "Outros lançamentos")[n % 4]
            charge(group, f"2026-11-{(n * 7 + card) % 27 + 1:02}", f"{SHOPS[(n + card) % len(SHOPS)]} BELO HORIZONTE", 850 + (n * 1337 + card * 91) % 24000)
        for n in range(10):
            abroad = 500 + n * 37
            charge("Viagens", f"2026-11-{n * 2 + 2:02}", f"CLOUDNOTES APP {n + 1} DUBLIN", abroad * 52 // 10, f"*** {reais(abroad)} DOLAR AMERICANO", f"Cotação do Dólar de {n * 2 + 2:02}/11: R$ 5,2000")
            charge("Impostos", f"2026-11-{n * 2 + 3:02}", "IOF - COMPRA NO EXTERIOR", abroad * 52 // 10 * 35 // 1000)
        for n, (bought, of) in enumerate((("2025-01-17", 24), ("2026-06-21", 10), ("2026-09-12", 3))):
            which = (2026 - int(bought[:4])) * 12 + 11 - int(bought[5:7]) + 1
            charge("Compras parceladas", bought, f"LOJA AZUL {n + 1} PARC {which:02}/{of:02} BELO HORIZONTE", 9646 + n)
        charge("Outros lançamentos", "2026-11-10", "ANUIDADE DIFERENCIADA TIT-PARC 03/12", 6000)
        charge("Pagamentos/Créditos", "2026-11-10", "DESC AUTOMATICO ANUD. TIT-PARC 03/12", -6000)
        charge("Pagamentos/Créditos", "2026-11-20", "PADARIA LUA MANAUS", -2250)
        blocks.append(Block(f"{whose} (Cartão {digits})", groups))
    return ourocard("SALDO FATURA ANTERIOR BR R$ 1.208,26", "05/11 PGTO DEBITO CONTA 1234 000012345 200 BR R$ -1.208,26", blocks), truth


# As Itaú prints it: two columns, whose lines the text of the file has side by side, and under them what is only to come.
SIDE_BY_SIDE = [
    "Banco Itaú S.A.", "Titular ANA TORRES SOUZA", "Cartão 5555.XXXX.XXXX.4321", "Vencimento: 05/12/2026", "Emissão: 28/11/2026", "Total desta fatura R$ 652,30",
    "Total da fatura anterior R$ 500,00", "Pagamento efetuado em 05/11 - 500,00", "Lançamentos: compras e saques", "ANA T SOUZA (final 4321)", "DATA ESTABELECIMENTO VALOR EM R$ DATA ESTABELECIMENTO VALOR EM R$",
    "03/11 SABOR MINEIRO 45,90 12/09 LOJA AZUL 03/10 120,00", "ALIMENTAÇÃO .BELO HORIZONTE VESTUÁRIO .BELO HORIZONTE",
    "07/11 POSTO BOA ROTA 150,00 14/11 DROGARIA VIDA NOVA 63,20", "VEÍCULOS .BELO HORIZONTE SAÚDE .BELO HORIZONTE",
    "09/11 MERCADO BOM CESTO 240,75 21/11 CAFE AURORA 8,00", "ALIMENTAÇÃO .BELO HORIZONTE ALIMENTAÇÃO .BELO HORIZONTE",
    "22/11 PADARIA REAL 24,45", "ALIMENTAÇÃO .BELO HORIZONTE", "Lançamentos no cartão (final 4321) 652,30", "Total dos lançamentos atuais 652,30",
    "Compras parceladas - próximas faturas", "12/09 LOJA AZUL 04/10 120,00", "Próxima fatura 120,00", "Demais faturas 720,00",
]  # fmt: skip


async def every_fatura(phones: Phones) -> None:
    """Read only, as above."""
    await the_casa(phones)
    data, truth = a_long_one()
    itau = await phones.conta("Itaú da Ana", "Itaú", "44", "5555-5", "Ana", "Ana Torres Souza")
    await phones.cartao("Itaú Visa", itau, 28, 5, Ana="4321")
    two = [("2026-11-05", "in", "500,00"), *((f"2026-11-{day}", "out", amount) for day, amount in (("03", "45,90"), ("07", "150,00"), ("09", "240,75"), ("14", "63,20"), ("21", "8,00"), ("22", "24,45"))), ("2026-09-12", "out", "120,00")]
    for name, file, cartao, wanted in (("fatura.pdf", data, "Ourocard", truth), ("Fatura_Itau.pdf", pdf([SIDE_BY_SIDE]), "Itaú Visa", [(*one, "4321") for one in two])):
        await phones.sends("Bruno", file, name, "a fatura do cartão")
        page = await phones.page()
        mine = [one for one in page["movimentos"] if one["conta"] == cartao]
        said = [(one["date"], one["way"], one["amount"], one["digits"]) for one in mine]
        phones.expect_same(f"{name}, line by line", said, wanted)
        phones.expect(f"{name}, the sum", [one["off"] for one in page["conferencia"]["extratos"] if one["conta"] == cartao], ["0,00"])


# --- a hundred lines -------------------------------------------------------------------------------------------------------------------

FOOD, BREAD, OUT = "Restaurantes", "Mercado|Restaurantes", "Transporte"
ASK = "?"  # nobody could know: people are asked
MOVED = "="  # it only changed place
# How often in the month, the bank's words, and what it is: the categorias that are right, MOVED, or ASK. "Saúde|?": either will do.
MONTH: list[tuple[int, str, str]] = [
    (6, "COMPRA CARTAO DEB MC SABOR MINEIRO REST", FOOD), (8, "COMPRA CARTAO DEB MC MERCADO BOM CESTO LT", "Mercado"), (5, "COMPRA CARTAO DEB MC POSTO BOA ROTA", OUT),
    (4, "COMPRA CARTAO DEB MC DROGARIA VIDA NOVA", "Saúde"), (10, "COMPRA CARTAO DEB MC PADARIA ESTRELA DAL", BREAD), (8, "COMPRA CARTAO DEB MC CAFE AURORA", FOOD),
    (4, "COMPRA CARTAO DEB MC ESTACIONAM CENTRO", OUT), (2, "COMPRA CARTAO DEB MC PET SHOP PATA LEVE", ASK), (2, "COMPRA CARTAO DEB MC SORVETERIA POLO", FOOD),
    (3, "COMPRA CARTAO DEB MC ACOUGUE BOI FELIZ", "Mercado"), (2, "COMPRA CARTAO DEB MC LIVRARIA PAGINA CLARA", "Educação"), (1, "COMPRA CARTAO DEB MC CINE LUA", "Diversão com a criança|?"),
    (2, "COMPRA CARTAO DEB MC J R ALIMENTOS LTDA", "Mercado|Restaurantes|?"), (1, "COMPRA CARTAO DEB MC M P COMERCIO ME", ASK), (4, "PIX ENVIADO RONALDA PEREIRA", ASK), (1, "PIX ENVIADO TIAGO NUNES", ASK),
    (1, "PIX ENVIADO IMOBILIARIA SOL LTDA", "Casa"), (1, "PIX ENVIADO ESCOLA GIRASSOL", "Educação"), (1, "PIX ENVIADO ACADEMIA CORPO SAO", "Saúde|?"), (2, "PIX RECEBIDO CARLA PRADO", ASK),
    (1, "DEBITO AUT. ENERGIA DO VALE", "Contas"), (1, "DEBITO AUT. AGUAS DO VALE SANEAMENTO", "Contas"), (1, "DEBITO AUT. LUA FIBRA INTERNET", "Contas"), (1, "DEBITO AUT. PLANO DE SAUDE VIDA", "Saúde"),
    (1, "TARIFA MENSALIDADE PACOTE SERVICOS", "Contas"), (2, "TARIFA AVULSA ENVIO PIX", "Contas"), (1, "IOF ADICIONAL PERIODO", "Contas"), (1, "TED RECEBIDA HORIZONTE AZUL TECN", ""), (2, "SAQUE DINHEIRO ATM", MOVED),
    (5, "APLICACAO CONTAMAX", MOVED), (5, "RESGATE CONTAMAX AUTOMATICO", MOVED), (5, "RENDIMENTO LIQUIDO DE CONTAMAX", ""), (1, "PAGAMENTO DE BOLETO CONDOMINIO JARDIM AZUL", "Casa"),
    (1, "PAGAMENTO DE BOLETO DETRAN LICENCIAMENTO", "Contas|Transporte"), (1, "ESTORNO COMPRA CARTAO DEB MC SABOR MINEIRO REST", FOOD), (1, "DEBITO AUT. SEGURO AUTO LUA", OUT),
    (1, "PIX ENVIADO STREAMING LUA", "Assinaturas"), (1, "COMPRA CARTAO DEB MC OTICA BOA VISTA", "Saúde"),
]  # fmt: skip
CAME_IN = ("PIX RECEBIDO", "TED RECEBIDA", "RESGATE", "RENDIMENTO", "ESTORNO")
# What people had told, by the bank's words: which of them, what they said the amount was more or less by, how many days before, and to whom it was.
TOLD: list[tuple[str, dict[int, tuple[int, int]], str, str]] = [
    ("SABOR MINEIRO REST", {0: (0, 0), 1: (-90, 0), 2: (0, 1), 3: (110, 1)}, "Sabor Mineiro", FOOD), ("MERCADO BOM CESTO LT", {0: (0, 0), 2: (0, 2), 3: (-248, 0), 5: (0, 0), 6: (352, 1)}, "Bom Cesto", "Mercado"),
    ("POSTO BOA ROTA", {0: (0, 0), 1: (0, 0), 3: (-117, 0)}, "Posto Boa Rota", OUT), ("DROGARIA VIDA NOVA", {0: (0, 0), 2: (-30, 0)}, "Farmácia Vida Nova", "Saúde"),
    ("PADARIA ESTRELA DAL", {0: (0, 0), 3: (0, 0), 4: (50, 0), 7: (0, 1)}, "Padaria Estrela Dalva", "Mercado"), ("CAFE AURORA", {1: (0, 0), 5: (0, 0)}, "Café Aurora", FOOD),
    ("J R ALIMENTOS LTDA", {0: (0, 0)}, "Cantina da Vila", FOOD), ("ESCOLA GIRASSOL", {0: (0, 0)}, "Escola Girassol", "Educação"),
]  # fmt: skip


def a_hundred() -> list[tuple[Line, str]]:
    """In the order of their days, each amount another one."""
    out, n = [], 0
    for times, words, what in MONTH:
        for at in range(times):
            n += 1
            cents = 7 + at if "RENDIMENTO" in words else 1230 + n * 211 + (at * 5077 + n * 1301) % 19000
            cents = 520000 if "TED" in words else cents
            out.append((Line((n * 11 + at * 5) % 27 + 2, cents if words.startswith(CAME_IN) else -cents, words), what))
    return sorted(out, key=lambda one: one[0].day)


async def a_hundred_lines(phones: Phones) -> None:
    await phones.conta("Santander da Ana", "Santander", "", "4444-4", "Ana", "Ana Torres Souza")
    lines, there = a_hundred(), {}
    for words, which, party, category in TOLD:
        its = [one for one, _ in lines if one.words.endswith(words) and one.cents < 0]
        for at, (off, before) in which.items():
            method = "pix" if "PIX" in its[at].words else "debit_card"
            there[its[at]] = await phones.told("Ana", f"2026-11-{its[at].day - before:02}", f"{(abs(its[at].cents) + off) / 100:.2f}", party, category, method)
    rows = [f"{one.day:02}/11/2026;{one.words};{n:06};{reais(one.cents)};{reais(left)}" for n, (one, left) in enumerate(with_balance([one for one, _ in lines]))]
    await phones.sends("Ana", "\n".join(["AGENCIA E CONTA: 0044 / 4444-4;;;;", "Data;Histórico;Documento;Valor (R$);Saldo (R$)", f"01/11/2026;SALDO ANTERIOR;;;{reais(OPENING)}", *rows]), "extrato.csv")
    page = await phones.begins()
    seen = {(int(one["date"][-2:]), one["way"], one["amount"]): one for one in page["movimentos"]}
    phones.expect("movimentos", len(seen), len(lines))
    for line, what in lines:
        one = seen.get((line.day, "in" if line.cents > 0 else "out", reais(abs(line.cents))))
        entry = one["entry"] if one else None
        if line in there:
            phones.expect(f"{line.day} {line.words}, told", entry and entry["number"], there[line])
            continue
        kind = "transfer" if what == MOVED else "expense" if line.cents < 0 else "refund" if line.words.startswith("ESTORNO") else "income"
        right = [(kind, one or None) for one in ("" if what == MOVED else what).split("|") if one != ASK]
        phones.expect(f"{line.day} {line.words} {reais(line.cents)}", (entry["kind"], entry["category"]) if entry else ASK, *right, *([ASK] if ASK in what else []))


# --- what people write --------------------------------------------------------------------------------------------------------------------

WRITTEN_ABOUT = [
    Line(5, -240000, "PIX ENVIADO IMOBILIARIA S"), Line(6, -78000, "PAG BOLETO ESC GIRASSOL LT"), Line(9, -18000, "PIX ENVIADO TIAGO NUNES"),
    Line(12, -15000, "PIX ENVIADO RONALDA PEREIRA"), Line(20, 30000, "PIX RECEBIDO CARLA PRADO"),
]  # fmt: skip


async def in_their_own_words(phones: Phones) -> None:
    await phones.conta("Nubank da Ana", "Nubank", "0001", "1234567-8", "Ana", "Ana Torres Souza")
    await phones.fixo("Aluguel", "Imobiliária Sol", "Casa", 5, "2.400,00", "2026-11")
    await phones.fixo("Escola", "Escola Girassol", "Educação", 7, "780,00", "2026-11")
    await phones.sends("Ana", ofx(*((f"{one.day:02}", f"{one.cents / 100:.2f}", one.words) for one in WRITTEN_ABOUT), closing=3000), "extrato.ofx", "segue o extrato")
    replies = await phones.asks("Bruno", ofx(("04", "-112.00", "PIX ENVIADO SABOR MINEIRO"), ("09", "-63.20", "PIX ENVIADO DROGARIA VIDA NOVA"), closing=100), "outro.ofx", "quanto saiu neste extrato?")
    phones.expect("a question sent with an extrato is only answered", (len(replies), "175,20" in "".join(replies)), (1, True))
    page = await phones.begins()

    def asked() -> list[str]:
        return [name for one in page["questions"] for name in ("Imobiliaria", "Girassol", "Tiago", "Ronalda", "Carla") if name in one["said"]]

    phones.expect("questions", asked(), ["Tiago", "Ronalda", "Carla"])
    await phones.writes("Ana", "almocei hoje no Sabor Mineiro, 38,90 no pix")  # nothing of the extrato
    page = await phones.page()
    phones.expect("questions after the lunch", asked(), ["Tiago", "Ronalda", "Carla"])
    await phones.writes("Ana", "o do Tiago foi o conserto do carro")
    page = await phones.page()
    phones.expect("questions after the first answer", asked(), ["Ronalda", "Carla"])
    await phones.writes("Bruno", "a Ronalda foi a faxina")
    await phones.writes("Ana", "a Carla me devolveu a parte dela do jantar no Sabor Mineiro")
    phones.expect("the end", (await phones.conferencia())["step"], "finished")
    ledger = [" ".join((one["day"][5:], one["person"], one["kind"], reais(one["cents"]), one["category"] or "-")) for one in await phones.ledger() if one["day"] <= "2026-12-04"]
    phones.expect_same("the ledger", ledger, [
        "11-05 Ana expense 2.400,00 Casa", "11-06 Ana expense 780,00 Educação", "11-09 Ana expense 180,00 Transporte", "11-12 Ana expense 150,00 Casa",
        "11-20 Ana refund 300,00 Restaurantes", "12-04 Ana expense 38,90 Restaurantes",
    ])  # fmt: skip


# --- the same amount, by chance ----------------------------------------------------------------------------------------------------------

# What the bank has, who was told of the same amount up to three days before, and the categoria that this has. First those that are another
# purchase, and then those that are the same one, under the name of the company.
BY_CHANCE = [
    (Line(10, -5000, "COMPRA CARTAO POSTO BOA ROTA"), 9, "Feira da Praça", "Mercado"), (Line(14, -12000, "COMPRA CARTAO LIVRARIA PAGINA CLARA"), 13, "Loja do Brinquedo", "Diversão com a criança"),
    (Line(18, -800, "COMPRA CARTAO PADARIA ESTRELA DALVA"), 17, "Café Aurora", "Restaurantes"), (Line(23, -6320, "COMPRA CARTAO MERCADO BOM CESTO"), 22, "Farmácia Vida Nova", "Saúde"),
]  # fmt: skip
OF_A_COMPANY = [
    (Line(9, -9650, "COMPRA CARTAO J R ALIMENTOS LTDA"), 7, "Cantina da Vila", "Restaurantes"), (Line(6, -25000, "PIX ENVIADO MARCOS PRADO"), 5, "Dentista", "Saúde"),
    (Line(16, -9000, "COMPRA CARTAO M A SANTOS ESTETICA"), 14, "Cabeleireiro", "Saúde"), (Line(20, -4730, "COMPRA CARTAO JOSE PEREIRA COMERCIO"), 19, "Hortifruti do Zé", "Mercado"),
]  # fmt: skip


async def by_chance(phones: Phones) -> None:
    await phones.conta("Nubank da Ana", "Nubank", "0001", "1234567-8", "Ana", "Ana Torres Souza")
    there = {}
    for line, day, party, category in (*BY_CHANCE, *OF_A_COMPANY):
        method = "pix" if "PIX" in line.words else "debit_card"
        there[line] = await phones.told("Ana", f"2026-11-{day:02}", f"{-line.cents / 100:.2f}", party, category, method)
    lines = sorted(there, key=lambda one: one.day)
    await phones.sends("Ana", ofx(*((f"{one.day:02}", f"{one.cents / 100:.2f}", one.words) for one in lines), closing=3000), "extrato.ofx")
    page = await phones.begins()
    came = {one["amount"]: one["entry"] and one["entry"]["number"] for one in page["movimentos"]}
    for line, *_ in BY_CHANCE:
        phones.expect(f"{line.words}, another purchase", came[reais(-line.cents)] != there[line], True)
    for line, *_ in OF_A_COMPANY:  # it is that one, or people are asked
        phones.expect(f"{line.words}, the one that was told", came[reais(-line.cents)], there[line], None)


CONFERENCIAS = [
    Played("a-month-of-the-casa", "Two contas, a fatura with two cards, and what was told before: from the files to the figures of the Painel, with questions only about what nobody could know.", a_month),
    Played("every-form-of-extrato", "The same movimentos as a CSV with one column of amounts and with two, a PDF with its columns out of order and an OFX: each is read whole, and nothing else in it is one.", every_form),
    Played("every-form-of-fatura", "150 charges on two cards, grouped by what they were for, in 240 lines; and a fatura with two columns side by side: each charge is read once, with its day, its year and its card.", every_fatura),
    Played("an-extrato-of-100-lines", "A hundred movimentos, 22 of them told before, most of those with another amount or day: each is the one that was told, a new one in its categoria, or a question.", a_hundred_lines),
    Played("a-conferencia-in-words", "\"Segue o extrato\" opens it and a question about another one does not, the fixos are known by a name cut short, a new gasto told meanwhile is no answer, and what either of them answers in their own words settles what was asked.", in_their_own_words),
    Played("the-same-amount-by-chance", "A purchase with the amount of another one told the day before is not that one, and one under the name of its company is, or is asked about.", by_chance),
]
