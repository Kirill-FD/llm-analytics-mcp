"""Единый визуальный стиль для всех графиков.

Критерий «Визуализация» в задании требует, чтобы графики были информативными,
подписанными и эстетичными. Чтобы это не зависело от аккуратности автора
каждого конкретного графика, оформление вынесено сюда и применяется
централизованно через :func:`finalize`.
"""

from __future__ import annotations

import warnings

import matplotlib

# Серверный рендеринг без дисплея — обязательно до импорта pyplot.
matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402
from matplotlib.ticker import FuncFormatter  # noqa: E402

#: Приглушённая палитра: читается и на экране, и в ч/б печати отчёта.
PALETTE: list[str] = [
    "#2F6F8F",  # глубокий синий — основной
    "#E07A5F",  # терракота — акцент
    "#81B29A",  # шалфей
    "#F2CC8F",  # песочный
    "#6D597A",  # сливовый
    "#3D5A80",  # индиго
]

POSITIVE = "#2A9D8F"
NEGATIVE = "#C1666B"
GRID = "#D9DEE3"
TEXT = "#22303C"
MUTED = "#6B7A88"

_BASE_RC = {
    "figure.dpi": 110,
    "savefig.dpi": 150,
    "savefig.bbox": "tight",
    "figure.facecolor": "white",
    "axes.facecolor": "white",
    "axes.edgecolor": GRID,
    "axes.labelcolor": TEXT,
    "axes.titlecolor": TEXT,
    "axes.titlesize": 13,
    "axes.titleweight": "bold",
    "axes.labelsize": 10.5,
    "axes.grid": True,
    "axes.axisbelow": True,
    "grid.color": GRID,
    "grid.linewidth": 0.7,
    "grid.alpha": 0.8,
    "xtick.color": MUTED,
    "ytick.color": MUTED,
    "xtick.labelsize": 9.5,
    "ytick.labelsize": 9.5,
    "legend.frameon": False,
    "legend.fontsize": 9.5,
    "font.size": 10.5,
    "font.family": "DejaVu Sans",
}


def apply_theme() -> None:
    """Применяет стиль глобально. Вызывается один раз при импорте пакета."""
    plt.rcParams.update(_BASE_RC)
    plt.rcParams["axes.prop_cycle"] = plt.cycler(color=PALETTE)


def finalize(
    fig: Figure,
    *,
    title: str,
    subtitle: str | None = None,
    source: str | None = None,
) -> Figure:
    """Добавляет заголовок, подзаголовок и подпись источника.

    Единая точка, через которую проходит каждый график, — поэтому ни один
    из них не может остаться без подписи.
    """
    # Отступы считаются в дюймах и переводятся в долю высоты фигуры.
    # Раньше они были заданы в долях напрямую, и на низких фигурах
    # (горизонтальные бар-чарты) подзаголовок наезжал на заголовок.
    height = max(fig.get_figheight(), 2.0)
    title_y = 1 - 0.30 / height
    subtitle_y = 1 - 0.62 / height
    top_rect = 1 - (1.02 if subtitle else 0.68) / height

    fig.suptitle(title, fontsize=14.5, fontweight="bold", color=TEXT, y=title_y, ha="center")

    if subtitle:
        fig.text(0.5, subtitle_y, subtitle, ha="center", va="top", fontsize=10, color=MUTED)

    if source:
        fig.text(0.99, 0.005, source, ha="right", va="bottom", fontsize=8, color=MUTED)

    for ax in fig.axes:
        for spine_name in ("top", "right"):
            if spine_name in ax.spines:
                ax.spines[spine_name].set_visible(False)

    # Colorbar и другие вспомогательные оси несовместимы с tight_layout —
    # в этом случае молча откатываемся на ручные отступы.
    with warnings.catch_warnings():
        warnings.simplefilter("error", UserWarning)
        try:
            fig.tight_layout(rect=(0, 0.02, 1, top_rect))
        except (UserWarning, ValueError):
            fig.subplots_adjust(top=top_rect, bottom=0.12, left=0.1, right=0.98)

    return fig


def format_money(value: float) -> str:
    """Компактное представление денежных сумм для подписей на графиках."""
    abs_value = abs(value)
    if abs_value >= 1_000_000:
        return f"${value / 1_000_000:.1f}M"
    if abs_value >= 1_000:
        return f"${value / 1_000:.0f}K"
    return f"${value:.0f}"


#: Колонки, значения которых имеет смысл показывать как деньги.
MONEY_TOKENS = ("sales", "revenue", "profit", "amount", "cost", "price",
                "выручк", "прибыл", "продаж", "сумм", "стоим")

#: Колонки-доли: показываются в процентах, а не в валюте.
RATIO_TOKENS = ("discount", "rate", "ratio", "share", "margin",
                "скидк", "доля", "маржа")


def format_value(column: str, value: float, max_abs: float | None = None) -> str:
    """Форматирует значение с учётом смысла колонки.

    Раньше все оси форматировались как деньги безусловно, из-за чего
    доли (Discount = 0.11) выводились как «$0» — подписи оси становились
    бесполезными. Теперь формат выбирается по имени колонки и масштабу.
    """
    name = str(column).lower()
    scale = max_abs if max_abs is not None else abs(value)

    if any(token in name for token in RATIO_TOKENS) and scale <= 1.5:
        return f"{value * 100:.0f}%"
    if any(token in name for token in MONEY_TOKENS):
        return format_money(value)
    if scale >= 1000:
        return f"{value:,.0f}".replace(",", "\u2009")
    if scale >= 10:
        return f"{value:,.1f}"
    return f"{value:,.2f}"


def value_formatter(column: str, max_abs: float) -> FuncFormatter:
    """Возвращает matplotlib-форматтер оси для конкретной колонки."""
    return FuncFormatter(lambda v, _: format_value(column, v, max_abs))
