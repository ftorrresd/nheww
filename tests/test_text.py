from decimal import Decimal

import pytest

from nheww.text import (
    METHOD_NAMES,
    fmt_money,
    in_one_line,
    laid_out,
    normalize,
    parse_amount,
    to_html,
    to_plain,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (45, "45.00"),
        (45.9, "45.90"),
        ("45,90", "45.90"),
        ("R$ 1.234,56", "1234.56"),
        ("1,234.56", "1234.56"),
        ("1.234", "1234.00"),
        ("12.5", "12.50"),
        ("0,005", "0.01"),
        (Decimal("10.005"), "10.01"),
    ],
)
def test_parse_amount_understands_brazilian_and_plain_numbers(raw, expected):
    assert parse_amount(raw) == Decimal(expected)


@pytest.mark.parametrize("raw", [0, -5, "abc", "", None, True, float("nan")])
def test_parse_amount_rejects_what_is_not_a_positive_value(raw):
    with pytest.raises(ValueError):
        parse_amount(raw)


def test_fmt_money_uses_brazilian_separators():
    assert fmt_money(Decimal("1234.5")) == "R$ 1.234,50"
    assert fmt_money("0.9") == "R$ 0,90"
    assert fmt_money(1234567.891) == "R$ 1.234.567,89"
    assert fmt_money(10, "USD") == "US$ 10,00"


def test_normalize_drops_accents_case_and_extra_spaces():
    assert normalize("  Alimentação   FORA ") == "alimentacao fora"
    assert normalize("Pão de Açúcar") == normalize("pao de acucar")


def test_html_escapes_everything_except_a_few_tags():
    out = to_html("<b>Total</b>: R$ 10 < R$ 20 & <script>x</script>")
    assert out == "<b>Total</b>: R$ 10 &lt; R$ 20 &amp; &lt;script&gt;x&lt;/script&gt;"


def test_html_keeps_entities_the_model_already_escaped():
    assert to_html("Pão &amp; Cia, 1 &lt; 2") == "Pão &amp; Cia, 1 &lt; 2"
    # An escaped tag is literal text, not formatting.
    assert to_html("escreva &lt;b&gt; para negrito") == "escreva &lt;b&gt; para negrito"
    assert to_html("AT&T &copy; R&D") == "AT&amp;T &amp;copy; R&amp;D"


def test_html_converts_markdown_the_model_may_fall_back_to():
    assert to_html("**Mercado**: ok") == "<b>Mercado</b>: ok"
    assert to_html("# Resumo\nlinha") == "<b>Resumo</b>\nlinha"


def test_html_drops_formatting_when_tags_do_not_nest():
    assert to_html("<b>aberto e <i>cruzado</b></i>") == "aberto e cruzado"
    assert to_html("<b>sem fechar") == "sem fechar"


def test_to_plain_removes_tags_and_entities():
    assert to_plain('<a href="tg://user?id=1">Ana</a>, 1 &lt; 2 <b>ok</b>') == "Ana, 1 < 2 ok"


def test_payment_methods_have_everyday_names_and_unknown_has_none():
    assert (METHOD_NAMES["pix"], METHOD_NAMES["credit_card"], METHOD_NAMES["direct_debit"]) == ("Pix", "crédito", "débito automático")
    assert "unknown" not in METHOD_NAMES  # an unknown method is simply left out of a line


@pytest.mark.parametrize(
    ("written", "text", "blocks"),
    [
        ("Oi, <b>Ana</b>.", "Oi, Ana.", []),
        ("Novembro:\n<pre>Mercado   R$ 1,00\nCasa  R$ 20,00</pre>\nSó isso.", "Novembro:\nMercado   R$ 1,00\nCasa  R$ 20,00\nSó isso.", [(1, 2)]),
        # A block begins and ends its own lines, also when the model did not break them.
        ("Novembro: <pre>\nCasa  R$ 2,00\n</pre>Só isso.", "Novembro:\nCasa  R$ 2,00\nSó isso.", [(1, 1)]),
        ("<pre><b>Casa</b>  2 &lt; 3</pre>\n\n<pre>Mercado  1</pre>", "Casa  2 < 3\n\nMercado  1", [(0, 0), (2, 2)]),
        ("nada <pre> </pre>aqui", "nada aqui", []),
        # What people wrote is text, and no block.
        ("&lt;pre&gt;a&lt;/pre&gt;", "<pre>a</pre>", []),
    ],
)
def test_the_lines_of_a_block_are_known(written, text, blocks):
    assert laid_out(written) == (text, blocks)
    assert to_plain(written) == text


def test_a_table_on_one_line_keeps_its_rows_apart():
    table = "Qual destes?\n<pre>Mercado    R$ 1,00\n-------\nCasa  R$ 20,00</pre>\nDiga qual."
    assert in_one_line(table) == "Qual destes? Mercado R$ 1,00; Casa R$ 20,00. Diga qual."
    assert in_one_line("Foi  no\nPix?") == "Foi no Pix?"


def test_an_amount_with_spaces_inside_is_one_figure_on_one_line():
    table = """<pre>Janeiro     R$   800,45
Março (até 18/03)     R$ 760,50
Abril   -R$   45,00
Maio   R$  -  45,00
Junho   - R$  45,00</pre>"""
    assert in_one_line(table) == (
        "Janeiro R$ 800,45; Março (até 18/03) R$ 760,50; Abril -R$ 45,00; Maio R$ -45,00; Junho -R$ 45,00"
    )
