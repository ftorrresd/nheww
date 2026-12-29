"""Word documents, DOCX and ODT: their text and their tables are read, and what is not is said (#63). Over HTTP, as a
phone sends them."""

from __future__ import annotations

import io
import re
import time
import zipfile

import pytest

from tests.helpers import rows_with, say, told, use
from tests.office import old_office
from tests.over_http import ana, bruno, casa  # noqa: F401 - fixtures
from tests.test_any_file import LUNCH, last_message
from tests.test_documents import careful, purchase, shops
from tests.test_files import FINAL, entry, exclude, on_disk, recorded, scheduler, send, upload
from tests.words import ODT_PICTURE, PICTURE, docx, odt, p, r, table

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

SECTION = '<w:sectPr>{}</w:sectPr>'


async def read(casa, phone, data: bytes) -> list[str]:
    """The lines the model is shown of a document."""
    casa.llm.queue(say("ok"))
    assert (await send(phone, data, key=str(time.monotonic_ns()), text="@nheww")).status_code == 201
    await casa.engine.idle()
    shown = last_message(casa).rpartition("which nobody said to you):\n")[2]
    return re.findall(r"^  \| ?(.*)$", shown, re.MULTILINE)


# --- what is read, and in which order ---------------------------------------------------------------


async def test_the_text_and_the_tables_of_a_docx_are_read_in_their_order(casa, ana):
    item = '<w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr>'
    document = docx(
        p("Orçamento ", "da reforma"),
        p("Tinta", props=item), p("Pincel", props=item), p(),
        table(["Serviço", "Dia", "Valor"], ["Pintura", "", "1.200,00"], ["<w:p/>", "<w:p/>", "<w:p/>"], [p("Mão de", ) + p("obra"), "2/12", "300,00"]),
        table(["Soma", "1.500,00"]).replace("<w:tcPr/>", '<w:tcPr><w:gridSpan w:val="2"/></w:tcPr>', 1),
        p("Total", "<w:r><w:tab/></w:r>", "1.500,00", "<w:r><w:br/></w:r>", "à vista"),
    )  # fmt: skip
    assert await read(casa, ana, document) == [
        "Orçamento da reforma", "Tinta", "Pincel", "Serviço | Dia | Valor", "Pintura |  | 1.200,00", "Mão de obra | 2/12 | 300,00", "Soma |  | 1.500,00",
        "Total\t1.500,00", "à vista",
    ]  # fmt: skip
    assert "(Word document: its text and its tables, which nobody said to you)" in last_message(casa)


async def test_the_text_and_the_tables_of_an_odt_are_read_in_their_order(casa, ana):
    def cell(text: str, times: int = 1) -> str:
        return f'<table:table-cell table:number-columns-repeated="{times}"><text:p>{text}</text:p></table:table-cell>'

    document = odt(
        '<text:h>Orçamento\n   da <text:span>reforma</text:span></text:h>',
        "<text:list><text:list-item><text:p>Tinta</text:p><text:list><text:list-item><text:p>Branca</text:p></text:list-item></text:list></text:list-item></text:list>",
        f"<table:table><table:table-header-rows><table:table-row>{cell('Serviço')}{cell('Valor')}</table:table-row></table:table-header-rows>"
        f"<table:table-row>{cell('9,00', 2)}<table:covered-table-cell><text:p>escondido</text:p></table:covered-table-cell>{cell('fim')}</table:table-row></table:table>",
        '<text:section><text:p>Total<text:tab/>1.500,00<text:line-break/>à<text:s text:c="3"/>vista</text:p></text:section>',
    )
    assert await read(casa, ana, document) == ["Orçamento da reforma", "Tinta", "Branca", "Serviço | Valor", "9,00 | 9,00 |  | fim", "Total\t1.500,00", "à   vista"]
    assert "(ODT document: its text and its tables" in last_message(casa)


async def test_a_table_inside_a_table_has_rows_of_its_own(casa, ana):
    inner = table(["Arroz", "20,00"], ["Feijão", "9,00"])
    document = docx(table(["Ana", p("Compras") + inner + p("Total 29,00")]), table([p("Um quadro") + p("em duas linhas")]))
    assert await read(casa, ana, document) == ["Ana | Compras", "Arroz | 20,00", "Feijão | 9,00", "Total 29,00", "Um quadro", "em duas linhas"]


async def test_headers_and_footers_that_are_shown_are_read_once(casa, ana):
    ref = '<w:{}Reference w:type="{}" r:id="rId{}"/>'
    first = SECTION.format(ref.format("header", "default", 1) + ref.format("header", "first", 2) + ref.format("footer", "default", 3))
    last = SECTION.format(ref.format("header", "default", 4) + ref.format("header", "even", 5) + ref.format("footer", "default", 3))
    document = docx(
        p("Um", props=first), p("Dois"), last,
        header1=p("Ateliê Ronalda"), header2=p("só na capa, que não há"), footer3=p("Página 1"),
        header4=p("Ateliê Ronalda"), header5=p("só nas pares, que são iguais às outras"),
    )  # fmt: skip
    assert await read(casa, ana, document) == ["Ateliê Ronalda", "Um", "Dois", "Página 1"]

    def page(name: str, following: str = "") -> str:
        return (
            f'<style:master-page style:name="{name}" style:next-style-name="{following}"><style:header><text:p>Topo {name}</text:p></style:header>'
            f'<style:header-first style:display="false"><text:p>oculto</text:p></style:header-first><style:footer><text:p>Pé</text:p></style:footer></style:master-page>'
        )

    document = odt("<text:p>Corpo</text:p>", automatic='<style:style style:master-page-name="Capa"/>', masters=page("A") + page("Capa", "Resto") + page("Resto") + page("Sem uso"))
    assert await read(casa, ana, document) == ["Topo A", "Topo Capa", "Topo Resto", "Corpo", "Pé"]


async def test_what_was_deleted_is_not_read_and_what_was_added_is(casa, ana):
    gone = "<w:del><w:r><w:delText>900,00</w:delText></w:r></w:del>"
    row = f"<w:tr><w:trPr><w:del/></w:trPr><w:tc>{p('Linha apagada')}</w:tc></w:tr>"
    document = docx(
        p("Aluguel ", gone, f"<w:ins>{r('950,00')}</w:ins>"),
        p(f"<w:moveFrom>{r('Multa')}</w:moveFrom>"),
        p("Vence ", props="<w:rPr><w:del/></w:rPr>"), p("dia 5"),
        table(["Água", "50,00"]).replace("</w:tbl>", f"{row}</w:tbl>"),
        p(f"<w:moveTo>{r('Multa')}</w:moveTo>"),
    )  # fmt: skip
    assert await read(casa, ana, document) == ["Aluguel 950,00", "Vence dia 5", "Água | 50,00", "Multa"]
    changes = "<text:tracked-changes><text:changed-region><text:deletion><text:p>900,00</text:p></text:deletion></text:changed-region></text:tracked-changes>"
    assert await read(casa, ana, odt(changes, '<text:p>Aluguel <text:change text:change-id="a"/>950,00</text:p>')) == ["Aluguel 950,00"]


async def test_text_boxes_and_footnotes_follow_their_paragraph_and_nothing_is_read_twice(casa, ana):
    box = f"<w:txbxContent>{p('Pago em Pix')}</w:txbxContent>"
    both = f'<w:r><mc:AlternateContent><mc:Choice Requires="wps"><w:drawing><wps:wsp><wps:txbx>{box}</wps:txbx></wps:wsp></w:drawing></mc:Choice><mc:Fallback><w:pict><v:shape><v:textbox>{box}</v:textbox></v:shape></w:pict></mc:Fallback></mc:AlternateContent></w:r>'
    note = '<w:r><w:footnoteReference w:id="2"/></w:r>'
    notes = f'<w:footnote w:id="0">{p("separador")}</w:footnote><w:footnote w:id="2">{p("Sem juros")}</w:footnote>'
    document = docx(p("Sinal", both, " de 10%", note, note), p("Fim"), footnotes=notes)
    assert await read(casa, ana, document) == ["Sinal de 10%", "Pago em Pix", "Sem juros", "Fim"]
    note = "<text:note><text:note-citation>1</text:note-citation><text:note-body><text:p>Sem juros</text:p></text:note-body></text:note>"
    box = "<draw:frame><draw:text-box><text:p>Pago em Pix</text:p></draw:text-box></draw:frame>"
    assert await read(casa, ana, odt(f"<text:p>Sinal{box} de 10%{note}</text:p>")) == ["Sinal de 10%", "Pago em Pix", "Sem juros"]


async def test_nothing_that_a_document_points_to_or_would_run_is_read_or_fetched(casa, ana):
    field = '<w:r><w:instrText>INCLUDETEXT "https://example.com/x"</w:instrText></w:r>'
    data = docx(p(field, "Contrato"), p('<w:hyperlink r:id="rId9">' + r("nosso site") + "</w:hyperlink>"), vbaProject1="<w:p>Sub AutoOpen</w:p>")
    assert await read(casa, ana, data) == ["Contrato", "nosso site"]


# --- a long one -------------------------------------------------------------------------------------


@pytest.mark.parametrize("format", ["docx", "odt"])
async def test_a_long_document_is_worked_through_line_by_line(casa, ana, format):
    casa.llm.respond = careful
    lines = [purchase(n) for n in range(1, 121)]
    made = docx(p("Gastos"), *map(p, lines)) if format == "docx" else odt("<text:p>Gastos</text:p>", *(f"<text:p>{line}</text:p>" for line in lines))
    await send(ana, made, text="@nheww registra")
    await casa.engine.idle()
    assert await shops(casa.store.db) == [f"Loja {n}" for n in range(1, 121)]
    name = {"docx": "documento do Word", "odt": "documento ODT"}[format]
    said = await told(casa)
    assert f"Recebi um {name} longo, com 121 linhas. Vou ler em partes" in said
    assert f"Lançamentos registrados do {name}: 120" in said and f"1 linha do {name} sem lançamento" in said


async def test_lines_that_were_not_understood_are_quoted_and_found_by_their_table(casa, ana):
    async def lazy(messages):
        return say("ok")

    casa.llm.respond = lazy
    await send(ana, docx(p("Gastos da casa"), table(["a", "b"]), table(*([str(n), "x"] for n in range(1, 61)))), text="@nheww")
    await casa.engine.idle()
    rows = [line for line in (await told(casa)).split("\n") if line.startswith("•")]
    assert rows[:3] == ["• Gastos da casa", "• linha 1 da tabela 1: a | b", "• linha 1 da tabela 2: 1 | x"] and rows[-1] == "• e mais 42 linhas"


async def test_past_the_limits_the_reply_says_from_where_on_nothing_was_read(casa, ana):
    casa.llm.respond = careful
    clause = "Cláusula {}: o inquilino <cuida> do jardim e das plantas que nele estão, sem exceção"
    await send(ana, docx(*(p(clause.format(n)) for n in range(1, 1600))), key="1", text="@nheww")
    await casa.engine.idle()
    assert (
        "⚠️ Não li o documento do Word de “Cláusula 1501: o inquilino &lt;cuida&gt; do jardim e das plantas” em diante: leio até 60 páginas, 1500 linhas "
        "ou 150 mil caracteres por arquivo. Envie o resto em outro arquivo, por favor."
    ) in await told(casa)
    assert 'from "Cláusula 1501: o inquilino <cuida> do jardim e das plantas" to the end' in casa.llm.last_context
    await send(ana, docx(table(*([str(n), "x"] for n in range(1, 1600)))), key="2", text="@nheww")
    await casa.engine.idle()
    assert "Não li o documento do Word da linha 1501 da tabela 1 em diante" in await told(casa)
    assert "from row 1501 of table 1 to the end" in casa.llm.last_context


async def test_past_the_limit_inside_a_paragraph_the_reply_quotes_where_it_stopped(casa, ana):
    casa.llm.respond = careful
    # Spaces are no letters of it, and end nothing in silence.
    text = "Começo" + " " * 200_000 + " ".join(f"palavra{n:05}" for n in range(1, 13_001))
    await send(ana, docx(p(text), p("Fim")), text="@nheww")
    await casa.engine.idle()
    [document] = await casa.store.documents(message_id=1)
    read = "".join(line.text for line in document.lines).split()
    assert len(read) > 11_000
    assert f"Não li o documento do Word de “palavra{len(read):05} " in await told(casa)


async def test_the_names_of_the_parts_may_be_written_with_the_bars_of_windows(casa, ana):
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(docx(p("Recibo")))) as made, zipfile.ZipFile(out, "w") as other:
        for name in made.namelist():
            other.writestr(name.replace("/", "\\"), made.read(name))
    assert await read(casa, ana, out.getvalue()) == ["Recibo"]


# --- pictures ---------------------------------------------------------------------------------------


async def test_the_reply_says_that_there_are_pictures_nobody_read(casa, ana):
    await read(casa, ana, docx(p("Recibos"), p(PICTURE)))
    assert "⚠️ Não li a imagem que está dentro do documento do Word. Se tiver algo para registrar nela, envie uma foto, por favor." in await told(casa)
    await read(casa, ana, odt(f"<text:p>Recibos{ODT_PICTURE}</text:p>", f"<text:p>{ODT_PICTURE}</text:p>"))
    assert "⚠️ Não li as 2 imagens que estão dentro do documento ODT. Se tiver algo para registrar nelas, envie uma foto, por favor." in await told(casa)
    assert "Pictures inside it, which nobody read: 2." in casa.llm.last_context
    assert casa.llm.images == []


PICTURES_ONLY = "Este documento só tem imagens, e não leio imagens que estão dentro dele. Envie cada uma como foto."
EMPTY = "Este arquivo está vazio. Veja se é o certo e envie de novo."
PASSWORD = "Este arquivo tem senha. Salve uma cópia sem senha, em PDF, e envie de novo."
BROKEN = "Não consegui abrir este arquivo. Salve como PDF ou envie uma foto."
HEAVY = "Este arquivo é pesado demais para mim. Envie só a parte que importa, em PDF ou foto."
ENTITY = '<!DOCTYPE x [<!ENTITY a "aaaaaaaaaa"><!ENTITY b SYSTEM "file:///etc/hostname">]>'
MILES = " " * (70 * 1024 * 1024)


def repeating() -> bytes:
    """A few tables inside each other, each cell of which stands for a million."""
    made = "<text:p>Oi</text:p>"
    for _ in range(8):
        cell = f'<table:table-cell table:number-columns-repeated="1000000">{made}</table:table-cell>'
        made = f'<table:table><table:table-row table:number-rows-repeated="1000000">{cell}</table:table-row></table:table>'
    return odt(made)


def looping() -> bytes:
    """Footnotes that name each other twice: read each time, they would never end."""
    twice = '<w:r><w:footnoteReference w:id="{0}"/><w:footnoteReference w:id="{0}"/></w:r>'
    notes = "".join(f'<w:footnote w:id="{n}">{p(f"nota {n}", twice.format((n + 1) % 60))}</w:footnote>' for n in range(60))
    return docx(p("Oi", twice.format(0)), footnotes=notes)


@pytest.mark.parametrize(
    ("made", "status", "why"),
    [
        (lambda: docx(p(PICTURE), p(PICTURE)), 422, PICTURES_ONLY),
        (lambda: odt(f"<text:p>{ODT_PICTURE}</text:p>"), 422, PICTURES_ONLY),
        (lambda: docx(p()), 415, EMPTY),
        (lambda: odt("<text:p/>"), 415, EMPTY),
        (lambda: old_office("EncryptedPackage"), 422, PASSWORD),
        (lambda: odt("<text:p>x</text:p>", manifest="<encryption-data/>"), 422, PASSWORD),
        (lambda: docx("<w:p>"), 422, BROKEN),
        (lambda: docx(p("Oi"), '<w:altChunk r:id="rId9"/>'), 422, BROKEN),
        (lambda: docx("<w:p><w:r><w:t>&a;&b;</w:t></w:r></w:p>", before=ENTITY), 422, BROKEN),
        (lambda: odt("<text:p>&a;&b;</text:p>", before=ENTITY), 422, BROKEN),
        (lambda: docx(p("Oi"), "<w:sdt>" * 100_000 + "</w:sdt>" * 100_000), 422, BROKEN),
        (lambda: docx(p("Oi"), MILES), 422, HEAVY),
        (lambda: docx(p("Oi", MILES)), 422, HEAVY),
        (lambda: docx(p("Oi"), '<w:sectPr><w:headerReference w:type="default" r:id="rId1"/></w:sectPr>', header1=MILES), 422, HEAVY),
        (lambda: odt("<text:p>Oi</text:p>", MILES), 422, HEAVY),
        (lambda: odt("<text:p>Oi</text:p>", manifest=MILES), 422, HEAVY),
    ],
)  # fmt: skip
async def test_what_cannot_be_read_is_refused_with_its_reason_and_nheww_goes_on(casa, ana, made, status, why):
    data = made()
    assert len(data) < 1_000_000
    answer = await upload(ana, data)
    assert (answer.status_code, answer.json()) == (status, {"error": why})
    assert on_disk(casa) == []
    assert await read(casa, ana, docx(p("Total 9,00"))) == ["Total 9,00"]


async def test_footnotes_that_lead_in_circles_are_read_once_each(casa, ana):
    casa.llm.respond = careful
    await send(ana, looping(), text="@nheww")
    await casa.engine.idle()
    assert "com 61 linhas" in await told(casa)


async def test_cells_that_stand_for_a_million_do_not_hold_nheww_up(casa, ana):
    casa.llm.queue(say("ok"))
    started = time.monotonic()
    assert (await upload(ana, repeating())).status_code == 200
    assert time.monotonic() - started < 20


# --- as a receipt -----------------------------------------------------------------------------------


async def test_a_document_is_the_receipt_and_opens_with_its_own_name(casa, ana):
    message = await recorded(casa, ana, data := docx(p("ZEBRA 70,50"), p(PICTURE)), name="girafa.docx")
    shown = (await entry(ana))["receipt"]
    assert (shown["id"], shown["what"], shown["name"]) == (message["files"][0]["id"], "Documento do Word", "girafa.docx")
    answer = await ana.get(f"/api/files/{shown['id']}")
    assert answer.content == data and "girafa.docx" in answer.headers["content-disposition"]
    assert answer.headers["content-disposition"].startswith("attachment;")
    assert answer.headers["content-type"] == "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    await exclude(ana)
    await scheduler(casa).tick(FINAL)
    assert rows_with(casa.store.db, "ZEBRA", "girafa") == [] and on_disk(casa) == []


@pytest.mark.parametrize(
    ("data", "sent", "name"),
    [(docx(p("x")), "conta.docm", "conta.docm"), (docx(p("x")), "conta.pdf", "conta.docx"), (odt("<text:p>x</text:p>"), "conta.ODT", "conta.odt")],
)
async def test_the_ending_of_the_name_is_that_of_what_it_is(casa, ana, data, sent, name):
    casa.llm.queue(say("ok"))
    [file] = (await send(ana, data, name=sent)).json()["files"]
    assert file["name"] == name


async def test_only_what_nheww_said_of_it_stays_when_the_message_is_deleted(casa, ana):
    casa.llm.respond = careful
    place = (await send(ana, docx(*(p(f"Regra {n}") for n in range(1500)), p("ZEBRA")), text="@nheww")).json()["id"]
    await casa.engine.idle()
    assert rows_with(casa.store.db, "ZEBRA")
    await ana.post("/api/conversa/delete", json={"place": place})
    assert all(row.startswith('INSERT INTO "messages"') and ",'out'," in row for row in rows_with(casa.store.db, "ZEBRA"))


async def test_a_lancamento_is_recorded_from_a_document(casa, ana):
    casa.llm.queue(use(("record_transaction", LUNCH)), say("-"))
    await send(ana, docx(table(["Sabor Mineiro", "70,50"])), text="@nheww registra")
    await casa.engine.idle()
    [made] = await casa.store.find_transactions()
    assert made["counterparty"] == "Sabor Mineiro"
