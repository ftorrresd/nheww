"""Charts for reports, rendered to PNG and sent to the chat.

Three forms, each for one job:
- "bar":     ranked horizontal bars, one hue      -> compare parts (gasto por categoria)
- "columns": columns over periods, 1-3 series     -> compare periods (mês a mês)
- "line":    lines over periods, 1-6 series       -> read a trend

The image is designed at 460 px wide (a phone screen in Telegram) and rendered at 3x.
Sizes below are in those design pixels. Numbers and labels use ink colors; only marks carry
the series color. The series palette is in a fixed order that keeps neighbours distinguishable
for colorblind readers.
"""

from __future__ import annotations

import io
import textwrap
from collections.abc import Sequence
from decimal import ROUND_HALF_UP, Decimal

import matplotlib

matplotlib.use("Agg")

from matplotlib.backends.backend_agg import FigureCanvasAgg  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402
from matplotlib.patches import FancyBboxPatch, Rectangle  # noqa: E402
from matplotlib.ticker import MaxNLocator  # noqa: E402

SURFACE = "#ffffff"
INK = "#191919"
INK_SECONDARY = "#666666"
GRID = "#e7e7e7"
BASELINE = "#c2c2c2"
SERIES_COLORS = ("#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17")

WIDTH = 460
PAD = 20
SCALE = 3  # device pixels per design pixel
MAX_BARS = 12
MAX_COLUMNS = 24
MAX_POINTS = 60

Series = tuple[str, Sequence[float]]


class ChartError(ValueError):
    """The chart cannot be drawn as asked; the message is written for the model, in English."""


def _pt(px: float) -> float:
    return px * 0.72  # design px -> points, at 100 design px per inch


def _fmt(value: float, unit: str, currency: str = "BRL", compact: bool = False) -> str:
    def br(number: float, places: int) -> str:
        # Halves round up, as people expect of money (format() alone rounds them to even).
        rounded = Decimal(str(number)).quantize(Decimal(1).scaleb(-places), ROUND_HALF_UP)
        text = f"{rounded if rounded else abs(rounded):,}"
        return text.replace(",", "§").replace(".", ",").replace("§", ".")

    if unit == "percent":
        return br(value, 1) + "%"
    if compact and abs(value) >= 1_000_000:
        body = br(value / 1_000_000, 1).removesuffix(",0") + " mi"
    elif compact and abs(value) >= 1_000:
        body = br(value / 1_000, 1).removesuffix(",0") + " mil"
    elif unit == "money" and abs(value) < 100 and value != int(value):
        body = br(value, 2)
    else:
        body = br(value, 0)
    if unit != "money":
        return body
    symbol = {"BRL": "R$", "USD": "US$", "EUR": "€"}.get(currency, currency)
    sign, body = ("-", body[1:]) if body.startswith("-") else ("", body)
    return f"{sign}{symbol} {body}"


def _short(label: str, width: int = 36) -> str:
    label = " ".join(str(label).split())
    return label if len(label) <= width else label[: width - 1].rstrip() + "…"


class _Sheet:
    """A fixed-width figure addressed in design pixels from the top-left corner."""

    def __init__(self, height: float) -> None:
        self.height = height
        self.fig = Figure(figsize=(WIDTH / 100, height / 100), dpi=100 * SCALE, facecolor=SURFACE)
        self.canvas = FigureCanvasAgg(self.fig)

    def text(self, x: float, y: float, s: str, size: float, color: str = INK, **kw):
        kw.setdefault("ha", "left")
        kw.setdefault("va", "top")
        return self.fig.text(
            x / WIDTH, 1 - y / self.height, s, fontsize=_pt(size), color=color, **kw
        )

    def text_width(self, s: str, size: float, weight: str = "normal") -> float:
        probe = self.fig.text(0, 0, s, fontsize=_pt(size), fontweight=weight)
        width = probe.get_window_extent(self.canvas.get_renderer()).width / SCALE
        probe.remove()
        return width

    def rect(self, x: float, y: float, w: float, h: float, color: str) -> None:
        self.fig.patches.append(
            Rectangle(
                (x / WIDTH, 1 - (y + h) / self.height),
                w / WIDTH,
                h / self.height,
                transform=self.fig.transFigure,
                facecolor=color,
                edgecolor="none",
            )
        )

    def axes(self, left: float, top: float, width: float, height: float):
        ax = self.fig.add_axes(
            (left / WIDTH, 1 - (top + height) / self.height, width / WIDTH, height / self.height)
        )
        ax.set_facecolor(SURFACE)
        for spine in ax.spines.values():
            spine.set_visible(False)
        ax.tick_params(length=0, labelsize=_pt(11), labelcolor=INK_SECONDARY)
        return ax

    def png(self) -> bytes:
        buffer = io.BytesIO()
        self.fig.savefig(buffer, format="png", facecolor=SURFACE)
        return buffer.getvalue()


def _header_lines(title: str, subtitle: str | None) -> tuple[list[str], list[str]]:
    return textwrap.wrap(title, 44)[:2] or [""], textwrap.wrap(subtitle or "", 60)[:2]


def _legend_rows(sheet: _Sheet, names: Sequence[str]) -> list[list[tuple[str, float]]]:
    """Lay legend entries out left to right, wrapping to a new row when the width runs out."""
    rows: list[list[tuple[str, float]]] = [[]]
    used = 0.0
    for name in names:
        width = 16 + sheet.text_width(name, 12) + 16  # swatch + gap, text, spacing
        if rows[-1] and used + width > WIDTH - 2 * PAD:
            rows.append([])
            used = 0.0
        rows[-1].append((name, width))
        used += width
    return rows


def _draw_header(sheet: _Sheet, title: str, subtitle: str | None, legend: Sequence[str]) -> float:
    """Draw title, subtitle and legend; return the y where the plot may start."""
    titles, subtitles = _header_lines(title, subtitle)
    y = PAD
    for line in titles:
        sheet.text(PAD, y, line, 15, INK, fontweight="bold")
        y += 21
    for line in subtitles:
        sheet.text(PAD, y + 1, line, 12, INK_SECONDARY)
        y += 17
    if legend:
        y += 8
        color = iter(SERIES_COLORS)
        for row in _legend_rows(sheet, legend):
            x = PAD
            for name, width in row:
                sheet.rect(x, y + 1, 10, 10, next(color))
                sheet.text(x + 16, y, name, 12, INK_SECONDARY)
                x += width
            y += 20
    return y + 14


def _header_height(sheet: _Sheet, title: str, subtitle: str | None, legend: Sequence[str]) -> float:
    titles, subtitles = _header_lines(title, subtitle)
    rows = len(_legend_rows(sheet, legend)) if legend else 0
    return PAD + 21 * len(titles) + 17 * len(subtitles) + (8 + 20 * rows if rows else 0) + 14


def _rounded_bar(
    ax,
    x: float,
    y: float,
    w: float,
    h: float,
    color: str,
    *,
    px_x: float,
    px_y: float,
    vertical: bool,
) -> None:
    """A bar with 4 px rounded corners at its data end and a square end on the baseline.

    The patch is extended past the baseline, where the axes clip it, so only the data end
    shows its rounding. px_x / px_y are design pixels per data unit on each axis.
    """
    length_px = (h if vertical else w) * (px_y if vertical else px_x)
    if length_px < 8:  # too short to round without distortion
        ax.add_patch(Rectangle((x, y), w, h, facecolor=color, edgecolor="none"))
        return
    radius = 4 / px_x
    overhang = 12 / (px_y if vertical else px_x)
    if vertical:
        y, h = y - overhang, h + overhang
    else:
        x, w = x - overhang, w + overhang
    ax.add_patch(
        FancyBboxPatch(
            (x, y),
            w,
            h,
            boxstyle=f"round,pad=0,rounding_size={radius}",
            mutation_aspect=px_x / px_y,
            facecolor=color,
            edgecolor="none",
            clip_on=True,
        )
    )


def _check(
    labels: Sequence[str], series: Sequence[Series], max_series: int, max_points: int
) -> None:
    if not labels:
        raise ChartError("The chart needs at least one label.")
    if not series:
        raise ChartError("The chart needs at least one series.")
    if len(series) > max_series:
        raise ChartError(f"Too many series for this kind of chart (maximum {max_series}).")
    if len(labels) > max_points:
        raise ChartError(f"Too many points ({len(labels)}); group them into {max_points} or fewer.")
    for name, values in series:
        if len(values) != len(labels):
            raise ChartError(f"Series {name!r} has {len(values)} values for {len(labels)} labels.")


def _bar(title, subtitle, labels, series, unit, currency, show_share) -> bytes:
    _check(labels, series, 1, 200)
    pairs = sorted(zip(labels, (float(v) for v in series[0][1]), strict=True), key=lambda p: -p[1])
    if any(v < 0 for _, v in pairs):
        raise ChartError("A bar chart cannot show negative values; use 'columns'.")
    if len(pairs) > MAX_BARS:
        rest = sum(v for _, v in pairs[MAX_BARS - 1 :])
        pairs = pairs[: MAX_BARS - 1] + [("Outros", rest)]
    total = sum(v for _, v in pairs)
    top = max((v for _, v in pairs), default=0) or 1

    def tip(value: float) -> str:
        text = _fmt(value, unit, currency)
        return f"{text} · {round(100 * value / total)}%" if show_share and total > 0 else text

    row, thickness = 40, 12
    probe = _Sheet(100)
    header = _header_height(probe, title, subtitle, [])
    gutter = max(probe.text_width(tip(v), 12) for _, v in pairs) + 10
    sheet = _Sheet(header + row * len(pairs) + PAD - 8)
    plot_top = _draw_header(sheet, title, subtitle, [])
    plot_w, plot_h = WIDTH - 2 * PAD - gutter, row * len(pairs)
    ax = sheet.axes(PAD, plot_top, plot_w, plot_h)
    ax.set_xlim(0, top)
    ax.set_ylim(0, len(pairs))
    ax.set_xticks([])
    ax.set_yticks([])
    px_x, px_y = plot_w / top, row
    for i, (label, value) in enumerate(pairs):
        base = len(pairs) - 1 - i  # first row on top
        bar_y = base + (8 / row)
        _rounded_bar(
            ax,
            0,
            bar_y,
            value,
            thickness / row,
            SERIES_COLORS[0],
            px_x=px_x,
            px_y=px_y,
            vertical=False,
        )
        ax.annotate(
            _short(label),
            (0, bar_y + thickness / row),
            xytext=(0, _pt(5)),
            textcoords="offset points",
            fontsize=_pt(12),
            color=INK,
            va="bottom",
            annotation_clip=False,
        )
        ax.annotate(
            tip(value),
            (value, bar_y + thickness / row / 2),
            xytext=(_pt(6), 0),
            textcoords="offset points",
            fontsize=_pt(12),
            color=INK_SECONDARY,
            va="center",
            annotation_clip=False,
        )
    return sheet.png()


def _value_axis(ax, low: float, high: float, unit: str, currency: str) -> tuple[float, float]:
    """Set a zero-based (or symmetric-safe) value axis with a few clean gridlines."""
    low, high = min(low, 0.0), max(high, 0.0)
    if high == low:
        high = low + 1
    ticks = [t for t in MaxNLocator(nbins=4, steps=[1, 2, 2.5, 5, 10]).tick_values(low, high)]
    low, high = min(low, ticks[0]), max(high, ticks[-1])
    ax.set_ylim(low, high)
    ax.set_yticks(ticks)
    ax.set_yticklabels([_fmt(t, unit, currency, compact=True) for t in ticks])
    ax.grid(axis="y", color=GRID, linewidth=_pt(1))
    ax.set_axisbelow(True)
    ax.axhline(0, color=BASELINE, linewidth=_pt(1), zorder=1.5)
    return low, high


def _period_axis(ax, labels: Sequence[str]) -> None:
    step = 1 if len(labels) <= 8 else 2 if len(labels) <= 16 else 3 if len(labels) <= 30 else 6
    positions = list(range(0, len(labels), step))
    ax.set_xticks(positions)
    ax.set_xticklabels([_short(labels[i], 10) for i in positions])
    ax.tick_params(axis="x", pad=_pt(6))


def _plot_frame(title, subtitle, legend, values, unit, currency):
    """Shared layout for the two period charts: header, value gutter, plot area."""
    probe = _Sheet(100)
    header = _header_height(probe, title, subtitle, legend)
    low, high = min(min(values), 0.0), max(max(values), 0.0)
    gutter = (
        max(probe.text_width(_fmt(v, unit, currency, compact=True), 11) for v in (low, high)) + 22
    )
    plot_h = 220
    sheet = _Sheet(header + plot_h + 30 + PAD - 6)
    plot_top = _draw_header(sheet, title, subtitle, legend)
    plot_w = WIDTH - PAD - gutter - PAD
    ax = sheet.axes(gutter, plot_top, plot_w, plot_h)
    return sheet, ax, plot_w, plot_h


def _columns(title, subtitle, labels, series, unit, currency) -> bytes:
    _check(labels, series, 3, MAX_COLUMNS)
    flat = [float(v) for _, values in series for v in values]
    legend = [name for name, _ in series] if len(series) > 1 else []
    sheet, ax, plot_w, plot_h = _plot_frame(title, subtitle, legend, flat, unit, currency)
    n, k = len(labels), len(series)
    ax.set_xlim(-0.5, n - 0.5)
    low, high = _value_axis(ax, min(flat), max(flat), unit, currency)
    px_x, px_y = plot_w / n, plot_h / (high - low)
    gap = 2 / px_x
    width = min(24 / px_x, (0.8 - gap * (k - 1)) / k)
    group = width * k + gap * (k - 1)
    for j, (_, values) in enumerate(series):
        for i, raw in enumerate(values):
            value = float(raw)
            x = i - group / 2 + j * (width + gap)
            if value >= 0 and low == 0:
                _rounded_bar(
                    ax, x, 0, width, value, SERIES_COLORS[j], px_x=px_x, px_y=px_y, vertical=True
                )
            else:
                ax.add_patch(
                    Rectangle(
                        (x, min(value, 0)),
                        width,
                        abs(value),
                        facecolor=SERIES_COLORS[j],
                        edgecolor="none",
                        zorder=2,
                    )
                )
            if k == 1 and n <= 8 and value:
                ax.annotate(
                    _fmt(value, unit, currency, compact=abs(value) >= 10_000),
                    (i, value),
                    xytext=(0, _pt(4) if value >= 0 else -_pt(4)),
                    textcoords="offset points",
                    ha="center",
                    va="bottom" if value >= 0 else "top",
                    fontsize=_pt(10.5),
                    color=INK,
                    annotation_clip=False,
                )
    _period_axis(ax, labels)
    return sheet.png()


def _line(title, subtitle, labels, series, unit, currency) -> bytes:
    _check(labels, series, len(SERIES_COLORS), MAX_POINTS)
    flat = [float(v) for _, values in series for v in values]
    legend = [name for name, _ in series] if len(series) > 1 else []
    sheet, ax, plot_w, plot_h = _plot_frame(title, subtitle, legend, flat, unit, currency)
    n = len(labels)
    end_room = (
        max(
            sheet.text_width(_fmt(float(v[-1]), unit, currency, compact=True), 10.5)
            for _, v in series
        )
        + 12
    )
    ax.set_xlim(-0.3, (n - 1) + max(0.3, end_room / plot_w * n))
    low, high = _value_axis(ax, min(flat), max(flat), unit, currency)
    px_y = plot_h / (high - low)
    labelled: list[float] = []
    for j, (_, values) in enumerate(series):
        ys = [float(v) for v in values]
        color = SERIES_COLORS[j]
        ax.plot(
            range(n),
            ys,
            color=color,
            linewidth=_pt(2),
            solid_joinstyle="round",
            solid_capstyle="round",
            zorder=3,
        )
        ax.plot(
            [n - 1],
            [ys[-1]],
            marker="o",
            markersize=_pt(8),
            markerfacecolor=color,
            markeredgecolor=SURFACE,
            markeredgewidth=_pt(2),
            zorder=4,
        )
        if n == 1:
            continue
        # Label the last value, unless it would sit on top of a label already placed.
        if all(abs(ys[-1] - other) * px_y >= 13 for other in labelled):
            ax.annotate(
                _fmt(ys[-1], unit, currency, compact=True),
                (n - 1, ys[-1]),
                xytext=(_pt(8), 0),
                textcoords="offset points",
                va="center",
                fontsize=_pt(10.5),
                color=INK,
                annotation_clip=False,
            )
            labelled.append(ys[-1])
    _period_axis(ax, labels)
    return sheet.png()


def render_chart(
    kind: str,
    title: str,
    labels: Sequence[str],
    series: Sequence[Series],
    *,
    unit: str = "money",
    subtitle: str | None = None,
    currency: str = "BRL",
    show_share: bool = False,
) -> bytes:
    """Render one chart and return PNG bytes. Raises ChartError when the data does not fit."""
    labels = [str(label) for label in labels]
    if kind == "bar":
        return _bar(title, subtitle, labels, series, unit, currency, show_share)
    if kind == "columns":
        return _columns(title, subtitle, labels, series, unit, currency)
    if kind == "line":
        return _line(title, subtitle, labels, series, unit, currency)
    raise ChartError(f"Unknown chart kind: {kind!r}. Use bar, columns or line.")
