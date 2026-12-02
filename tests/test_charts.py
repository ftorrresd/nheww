import pytest

from nheww.charts import ChartError, _fmt, render_chart

PNG = b"\x89PNG\r\n\x1a\n"
MONTHS = ["set", "out", "nov"]


@pytest.mark.parametrize(
    ("kind", "labels", "series"),
    [
        ("bar", ["Mercado", "Moradia", "Lazer"], [("Gastos", [900, 2500.5, 120])]),
        ("bar", [f"Categoria {i}" for i in range(20)], [("Gastos", list(range(1, 21)))]),  # folds into "Outros"
        ("bar", ["Vazio"], [("Gastos", [0])]),
        ("columns", MONTHS, [("Gastos", [8000, 9100, 7500])]),
        ("columns", MONTHS, [("Receitas", [15000, 15000, 16000]), ("Despesas", [8000, 9100, 7500])]),
        ("columns", MONTHS, [("Saldo", [500, -750, 0])]),
        ("line", MONTHS, [("Mercado", [1800, 1950, 2100]), ("Lazer", [300, 280, 310])]),
        ("line", ["nov"], [("Mercado", [1800])]),
    ],
)
def test_every_chart_form_renders_a_png(kind, labels, series):
    png = render_chart(kind, "Título do gráfico", labels, series, subtitle="Novembro de 2026")
    assert png.startswith(PNG) and len(png) > 5000


@pytest.mark.parametrize(
    ("kind", "labels", "series", "message"),
    [
        ("bar", ["a", "b"], [("s", [1])], "1 values for 2 labels"),
        ("bar", ["a"], [("s", [-1])], "negative"),
        ("bar", ["a"], [("s", [1]), ("t", [2])], "Too many series"),
        ("columns", MONTHS, [(str(i), [1, 2, 3]) for i in range(4)], "Too many series"),
        ("line", [], [("s", [])], "at least one label"),
        ("pie", ["a"], [("s", [1])], "Unknown chart kind"),
    ],
)
def test_data_that_does_not_fit_is_explained(kind, labels, series, message):
    with pytest.raises(ChartError, match=message):
        render_chart(kind, "x", labels, series)


def test_numbers_are_written_the_brazilian_way():
    assert _fmt(1234.5, "money") == "R$ 1.235"
    assert _fmt(45.9, "money") == "R$ 45,90"
    assert _fmt(-750, "money") == "-R$ 750"
    assert _fmt(12500, "money", compact=True) == "R$ 12,5 mil"
    assert _fmt(3_400_000, "money", compact=True) == "R$ 3,4 mi"
    assert _fmt(2000, "number", compact=True) == "2 mil"
    assert _fmt(37.25, "percent") == "37,3%"
    assert _fmt(-0.2, "number") == "0"
