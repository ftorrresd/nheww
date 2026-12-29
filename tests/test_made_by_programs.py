"""XML and JSON files (#68): what is in them reaches the model a record to a line, and not as programs lay it out.
Over HTTP, as a phone sends them."""

from __future__ import annotations

import json
import re

import pytest

from nheww.formats import LARGEST_FILE
from tests.helpers import rows_with, say, use
from tests.made_by_programs import SIGNED, indented, nota, purchases
from tests.over_http import ana, bruno  # noqa: F401 - fixtures
from tests.test_files import casa, entry, send, upload  # noqa: F401 - the casa is a fixture
from tests.test_statements import given, ledger, shown, told

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name


async def read(casa, ana, data: str | bytes, key: str = "1", name: str = "nota.xml") -> list[str]:
    """What the model is shown of a file that fits one run."""
    casa.llm.respond = None
    casa.llm.queue(say("Li o arquivo, Ana."))
    answer = await send(ana, data.encode() if isinstance(data, str) else data, key=key, text="@nheww", name=name)
    assert answer.status_code == 201, answer.text
    await casa.engine.idle()
    new = casa.llm.last_context.split("↑ NEW MESSAGE")[0].rsplit("attachment #", 1)[1]
    return [line[4:] for line in new.split("\n") if line.startswith("  | ")]


class Reader:
    """Plays a careful model on a file read in parts: `takes` gives the entry of a line, or None."""

    def __init__(self, takes) -> None:
        self.takes = takes
        self.lines: list[str] = []
        self.contexts: list[str] = []

    async def __call__(self, messages: list[dict]):
        if len(messages) > 2:
            return say("ok")
        self.contexts.append(messages[1]["content"])
        calls = []
        for row in shown(messages):
            number, _, line = row.partition("| ")
            self.lines.append(line)
            made = self.takes(line)
            calls.append(("record_transaction", made | {"lines": number}) if made else ("set_lines_aside", {"lines": number, "reason": "not_an_entry"}))
        return use(*calls) if calls else say("✅ Li o arquivo, Ana.")


def purchase(line: str) -> dict | None:
    found = re.match(r"transactions \d+: .*date: ([\d-]+); description: ([^;]+); amount: -([\d.]+)", line)
    return found and {
        "kind": "expense", "amount": found[3], "printed_date": found[1], "description": found[2], "counterparty": found[2], "category": "Mercado", "method": "debit_card",
    }  # fmt: skip


def whole_nota(line: str) -> dict | None:
    total = re.match(r"total › ICMSTot: .*vNF: ([\d.]+)", line)
    return total and {
        "kind": "expense", "amount": total[1], "printed_date": "2026-12-01", "printed_time": "18:42", "description": "Compras", "counterparty": "Girassol",
        "category": "Mercado", "method": "pix",
    }  # fmt: skip


# --- a record is a line -----------------------------------------------------------------------------


async def test_a_nota_is_read_a_record_to_a_line_under_where_it_belongs(casa, ana):
    assert await read(casa, ana, nota(2)) == [
        "nfeProc: versao: 4.00; xmlns: (endereço omitido)",
        "[nfeProc › NFe]",
        "infNFe: Id: NFe1326; versao: 4.00",
        "[nfeProc › NFe › infNFe]",
        "ide: cUF: 13; natOp: VENDA; mod: 65; nNF: 4821; dhEmi: 2026-12-01T18:42:10-03:00",
        "emit: CNPJ: 00000000000191; xNome: SUPERMERCADO GIRASSOL LTDA; xFant: GIRASSOL; "
        "enderEmit (xLgr: RUA DAS FLORES; nro: 10; xMun: BELO HORIZONTE; UF: MG)",
        "det 1: nItem: 1; prod (cProd: 7001; cEAN: 7890000000001; xProd: FEIJÃO CARIOCA 1KG; NCM: 10063021; CFOP: 5102; uCom: UN; qCom: 1.0000; "
        "vUnCom: 6.3700; vProd: 6.37); imposto (vTotTrib: 1.27; ICMS › ICMS00 (orig: 0; CST: 00; vBC: 6.37; pICMS: 20.0000; vICMS: 1.27); "
        "PIS › PISAliq (CST: 01; vBC: 6.37; pPIS: 1.6500; vPIS: 0.11))",
        "det 2: nItem: 2; prod (cProd: 7002; cEAN: 7890000000002; xProd: CAFÉ TORRADO 500G; NCM: 10063021; CFOP: 5102; uCom: UN; qCom: 1.0000; "
        "vUnCom: 7.7400; vProd: 7.74); imposto (vTotTrib: 1.55; ICMS › ICMS00 (orig: 0; CST: 00; vBC: 7.74; pICMS: 20.0000; vICMS: 1.55); "
        "PIS › PISAliq (CST: 01; vBC: 7.74; pPIS: 1.6500; vPIS: 0.13))",
        "total › ICMSTot: vProd: 14.11; vDesc: 0.00; vNF: 14.11",
        "pag › detPag: tPag: 17; xPag: PIX; vPag: 14.11",
        "[nfeProc › NFe]",
        "Signature: xmlns: (endereço omitido); DigestValue: (código omitido); SignatureValue: (código omitido); X509Certificate: (código omitido)",
        "[nfeProc]",
        "protNFe: nProt: 113260000000001; xMotivo: Autorizado o uso da NF-e",
    ]


async def test_a_json_is_read_the_same_way(casa, ana):
    assert await read(casa, ana, purchases(2), name="compras.json") == [
        "account: bank: Banco Lua Azul; holder: Ana",
        "transactions 1: id: (código omitido); date: 2026-11-02; description: FARMÁCIA GIRASSOL 1; amount: -1.5; currency: BRL",
        "transactions 2: id: (código omitido); date: 2026-11-03; description: POSTO CENTRAL 2; amount: -2.5; currency: BRL",
    ]


@pytest.mark.parametrize("written", [nota(3), purchases(30)], ids=["xml", "json"])
async def test_the_layout_changes_nothing(casa, ana, written):
    loose = indented(written) if written[0] == "<" else json.dumps(json.loads(written), indent=4, ensure_ascii=False)
    assert len(loose.splitlines()) > 60
    lines = await read(casa, ana, written)
    assert len(lines) > 10 and lines == await read(casa, ana, loose.replace("\n", "\r\n"), key="2")


ODD = {
    "attributes and text of their own": ('<c><valor moeda="BRL">10,50</valor><loja/></c>', ["c: valor: 10,50 (moeda: BRL); loja: (vazio)"]),
    "repeated names": ("<c><tag>a</tag><tag>b</tag><n>1</n></c>", ["c: tag: a | b; n: 1"]),
    "words around a tag": ("<p>Oi, <b>Ana</b> Souza<!-- pago --></p>", ["p: Oi, … Souza (b: Ana; comentário: pago)"]),
    "entities and cdata": ("<c><a>Ronalda &amp; Filhos &#233;</a><b><![CDATA[1 < 2]]></b></c>", ["c: a: Ronalda & Filhos é; b: 1 < 2"]),
    "records with attributes only": ('<c><x v="1"/><x v="2"/></c>', ["[c]", "x 1: v: 1", "x 2: v: 2"]),
    "nothing": ('{"a": null, "b": "", "c": [], "d": {}, "e": false, "f": 0}', ["a: null; b: (vazio); c: (vazio); d: (vazio); e: false; f: 0"]),
    "plain values": ('{"tags": ["casa", "luz"], "n": 1}', ["tags: casa | luz; n: 1"]),
    "a list at the top": ('[{"v": 1}, {"v": 2}, 3]', ["item: 3", "item 1: v: 1", "item 2: v: 2"]),
    "a list of one": ('{"compras": [{"v": 1}]}', ["compras 1: v: 1"]),
    "lists within lists": ('{"linhas": [["05/11", "CAFE", -8.00], ["06/11", "FEIRA", -9.00]]}', ["linhas 1: 05/11 | CAFE | -8.00", "linhas 2: 06/11 | FEIRA | -9.00"]),
    "records within records": (
        '{"meses": [{"mes": "nov", "compras": [{"v": 1}, {"v": 2}]}, {"mes": "dez", "compras": [{"v": 3}]}]}',
        ["meses 1: mes: nov", "meses 1 › compras 1: v: 1", "meses 1 › compras 2: v: 2", "meses 2: mes: dez", "meses 2 › compras 1: v: 3"],
    ),
    "numbers": ('{"a": 12345678901234567890.10, "b": 1.50, "c": -0, "d": 1E+2}', ["a: 12345678901234567890.10; b: 1.50; c: -0; d: 1E+2"]),
    "the same name twice": ('{"v": 1, "v": 2}', ["v: 1 | 2"]),
}


@pytest.mark.parametrize(("written", "lines"), ODD.values(), ids=ODD)
async def test_whatever_is_in_it_is_read_or_told(casa, ana, written, lines):
    assert await read(casa, ana, written) == lines
