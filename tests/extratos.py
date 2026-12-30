"""OFX files as the banks in Brazil write them, of invented contas and people (#76)."""

from __future__ import annotations

HEAD = """OFXHEADER:100
DATA:OFXSGML
VERSION:102
SECURITY:NONE
ENCODING:USASCII
CHARSET:1252
COMPRESSION:NONE

"""


def ofx(*movimentos: tuple, first: str = "20261101", last: str = "20261130", closing: float | None = 1000, as_of: str | None = None,
        bank: str = "0260", org: str = "NU PAGAMENTOS S.A.", agency: str = "1", number: str = "1234567-8", kind: str = "CHECKING", card: bool = False) -> str:
    """The extrato of a conta. A movimento is (day, amount as the bank writes it, words, and its FITID if it has one):
    ("05", "-45.00", "Compra no débito - SABOR MINEIRO"). `day`: of November, or all of it."""
    rows = "".join(
        f"<STMTTRN>\n<TRNTYPE>{'DEBIT' if str(amount).startswith('-') else 'CREDIT'}\n<DTPOSTED>{day if len(day) == 8 else f'202611{day}'}000000[-3:BRT]\n"
        f"<TRNAMT>{amount}\n" + (f"<FITID>{more[0]}\n" if more else "") + f"<MEMO>{text}\n</STMTTRN>\n"
        for day, amount, text, *more in movimentos
    )
    of, account = ("CCSTMTRS", "CCACCTFROM") if card else ("STMTRS", "BANKACCTFROM")
    named = f"<ACCTID>{number}" if card else (f"<BANKID>{bank}" if bank else "") + (f"<BRANCHID>{agency}" if agency else "") + f"<ACCTID>{number}<ACCTTYPE>{kind}"
    balance = "" if closing is None else f"<LEDGERBAL><BALAMT>{closing:.2f}<DTASOF>{as_of or last}000000[-3:BRT]</LEDGERBAL>"
    return (
        f"{HEAD}<OFX>\n<SIGNONMSGSRSV1><SONRS><DTSERVER>00000000000000<LANGUAGE>POR<FI><ORG>{org}<FID>{bank}</FI></SONRS></SIGNONMSGSRSV1>\n"
        f"<BANKMSGSRSV1><STMTTRNRS><{of}><CURDEF>BRL<{account}>{named}</{account}>\n<BANKTRANLIST><DTSTART>{first}<DTEND>{last}\n{rows}</BANKTRANLIST>"
        f"{balance}</{of}></STMTTRNRS></BANKMSGSRSV1>\n</OFX>\n"
    )
