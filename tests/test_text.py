from decimal import Decimal

import pytest

from nheww.models import Member
from nheww.text import (
    apply_mentions,
    fmt_money,
    normalize,
    parse_amount,
    split_message,
    to_plain,
    to_telegram_html,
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


def test_html_escapes_everything_except_telegram_tags():
    out = to_telegram_html("<b>Total</b>: R$ 10 < R$ 20 & <script>x</script>")
    assert out == "<b>Total</b>: R$ 10 &lt; R$ 20 &amp; &lt;script&gt;x&lt;/script&gt;"


def test_html_keeps_entities_the_model_already_escaped():
    assert to_telegram_html("Pão &amp; Cia, 1 &lt; 2") == "Pão &amp; Cia, 1 &lt; 2"
    # An escaped tag is literal text, not formatting.
    assert to_telegram_html("escreva &lt;b&gt; para negrito") == "escreva &lt;b&gt; para negrito"
    assert to_telegram_html("AT&T &copy; R&D") == "AT&amp;T &amp;copy; R&amp;D"


def test_html_converts_markdown_the_model_may_fall_back_to():
    assert to_telegram_html("**Mercado**: ok") == "<b>Mercado</b>: ok"
    assert to_telegram_html("# Resumo\nlinha") == "<b>Resumo</b>\nlinha"


def test_html_drops_formatting_when_tags_do_not_nest():
    assert to_telegram_html("<b>aberto e <i>cruzado</b></i>") == "aberto e cruzado"
    assert to_telegram_html("<b>sem fechar") == "sem fechar"


def test_to_plain_removes_tags_and_entities():
    assert to_plain('<a href="tg://user?id=1">Ana</a>, 1 &lt; 2 <b>ok</b>') == "Ana, 1 < 2 ok"


def test_split_message_keeps_each_part_within_the_limit():
    text = "\n\n".join(f"parágrafo {i} " + "x" * 300 for i in range(40))
    parts = split_message(text, limit=1000)
    assert len(parts) > 1
    assert all(len(p) <= 1000 for p in parts)
    assert "".join(parts).replace("\n", "") == text.replace("\n", "")


def test_mentions_become_real_notifications():
    ana = Member(1, 111, "Ana", "ana_s")
    bruno = Member(2, 222, "Bruno", None)
    out = apply_mentions("@Bruno e @ana_s, vejam. email@bruno.com", [ana, bruno])
    assert '<a href="tg://user?id=222">Bruno</a>' in out
    assert "@ana_s" in out  # a real username already notifies
    assert "email@bruno.com" in out  # not a mention
