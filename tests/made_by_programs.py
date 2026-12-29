"""An invented nota fiscal in XML and an invented list of purchases in JSON, as programs write them: on one line."""

from __future__ import annotations

import base64
import hashlib
import json
from xml.dom import minidom

GOODS = ["ARROZ TIPO 1 5KG", "FEIJÃO CARIOCA 1KG", "CAFÉ TORRADO 500G", "PÃO DE FORMA", "SABÃO EM PÓ 1,6KG"]
SHOPS = ["PADARIA SABOR MINEIRO", "FARMÁCIA GIRASSOL", "POSTO CENTRAL"]
SIGNED = base64.b64encode(b"".join(hashlib.sha512(bytes([n])).digest() for n in range(24))).decode()


def price(number: int) -> float:
    return 5 + number * 1.37


def nota(items: int) -> str:
    total = sum(round(price(n), 2) for n in range(1, items + 1))
    rows = "".join(
        f'<det nItem="{n}"><prod><cProd>{7000 + n}</cProd><cEAN>789{n:010d}</cEAN><xProd>{GOODS[n % 5]}</xProd><NCM>10063021</NCM>'
        f"<CFOP>5102</CFOP><uCom>UN</uCom><qCom>1.0000</qCom><vUnCom>{price(n):.4f}</vUnCom><vProd>{price(n):.2f}</vProd></prod>"
        f"<imposto><vTotTrib>{price(n) * 0.2:.2f}</vTotTrib><ICMS><ICMS00><orig>0</orig><CST>00</CST><vBC>{price(n):.2f}</vBC>"
        f"<pICMS>20.0000</pICMS><vICMS>{price(n) * 0.2:.2f}</vICMS></ICMS00></ICMS><PIS><PISAliq><CST>01</CST><vBC>{price(n):.2f}</vBC>"
        f"<pPIS>1.6500</pPIS><vPIS>{price(n) * 0.0165:.2f}</vPIS></PISAliq></PIS></imposto></det>"
        for n in range(1, items + 1)
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?><nfeProc versao="4.00" xmlns="http://www.portalfiscal.inf.br/nfe"><NFe><infNFe Id="NFe1326" versao="4.00">'
        "<ide><cUF>13</cUF><natOp>VENDA</natOp><mod>65</mod><nNF>4821</nNF><dhEmi>2026-12-01T18:42:10-03:00</dhEmi></ide>"
        "<emit><CNPJ>00000000000191</CNPJ><xNome>SUPERMERCADO GIRASSOL LTDA</xNome><xFant>GIRASSOL</xFant>"
        "<enderEmit><xLgr>RUA DAS FLORES</xLgr><nro>10</nro><xMun>BELO HORIZONTE</xMun><UF>MG</UF></enderEmit></emit>"
        f"{rows}<total><ICMSTot><vProd>{total:.2f}</vProd><vDesc>0.00</vDesc><vNF>{total:.2f}</vNF></ICMSTot></total>"
        f"<pag><detPag><tPag>17</tPag><xPag>PIX</xPag><vPag>{total:.2f}</vPag></detPag></pag></infNFe>"
        f'<Signature xmlns="http://www.w3.org/2000/09/xmldsig#"><DigestValue>{base64.b64encode(hashlib.sha1(b"1").digest()).decode()}</DigestValue>'
        f"<SignatureValue>{SIGNED[:342]}==</SignatureValue><X509Certificate>{SIGNED}</X509Certificate></Signature></NFe>"
        "<protNFe><nProt>113260000000001</nProt><xMotivo>Autorizado o uso da NF-e</xMotivo></protNFe></nfeProc>"
    )


def indented(xml: str) -> str:
    return minidom.parseString(xml).toprettyxml(indent="  ")


def purchases(count: int) -> str:
    rows = [
        {"id": hashlib.md5(str(n).encode()).hexdigest(), "date": f"2026-11-{n % 28 + 1:02}", "description": f"{SHOPS[n % 3]} {n}", "amount": -(n + 0.5), "currency": "BRL"}
        for n in range(1, count + 1)
    ]
    return json.dumps({"account": {"bank": "Banco Lua Azul", "holder": "Ana"}, "transactions": rows}, ensure_ascii=False, separators=(",", ":"))
