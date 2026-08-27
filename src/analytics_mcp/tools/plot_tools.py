"""Инструменты построения графиков.

Каждый возвращает :class:`PlotResult`. Транспорт сам решает, что с ним
делать: MCP покажет картинку в чате, REST отдаст ссылку. Инструменту
об этом знать не нужно.
"""

from __future__ import annotations

from typing import Literal

from analytics_mcp.core.datasets import store
from analytics_mcp.core.models import PlotResult
from analytics_mcp.core.registry import tool
from analytics_mcp.skills.visualization import visualization_skill


def _label(record) -> str:  # noqa: ANN001 — внутренний хелпер
    """Подпись источника, попадающая в угол каждого графика."""
    return f"analytics_mcp · {record.dataset_id} · {len(record.df):,} строк".replace(",", " ")


@tool(tags=("viz",), skill="VisualizationSkill", title="График динамики")
def plot_trend(
    x_col: str,
    y_col: str,
    dataset_id: str | None = None,
    freq: Literal["D", "W", "ME", "QE", "YE"] = "ME",
    agg: Literal["sum", "mean", "median", "count"] = "sum",
    rolling: int = 3,
) -> PlotResult:
    """Строит график динамики метрики во времени.

    На графике три линии: фактические значения, скользящее среднее и
    линейный тренд. Числовая выжимка в ответе содержит направление тренда,
    пик, минимум и изменение в процентах — используйте именно её для
    количественных утверждений в тексте, а не «на глаз» по картинке.

    Args:
        x_col: Колонка с датой (например, ``"Order Date"``).
        y_col: Числовая метрика (например, ``"Sales"``).
        dataset_id: Датасет. По умолчанию — последний использованный.
        freq: Период агрегации: ``D`` день, ``W`` неделя, ``ME`` месяц,
            ``QE`` квартал, ``YE`` год.
        agg: Способ агрегации внутри периода.
        rolling: Окно скользящего среднего в периодах. 0 — не показывать.
    """
    record = store.get(dataset_id)
    return visualization_skill.plot_trend(
        record.df, x_col, y_col,
        freq=freq, agg=agg, rolling=rolling or None,
        source_label=_label(record),
    )


@tool(tags=("viz",), skill="VisualizationSkill", title="График распределения")
def plot_distribution(
    col: str,
    dataset_id: str | None = None,
    bins: int = 30,
    top_n: int = 12,
) -> PlotResult:
    """Строит распределение значений колонки.

    Тип графика подбирается автоматически: для числовой колонки —
    гистограмма с боксплотом, для категориальной — горизонтальный
    бар-чарт долей. Указывать тип вручную не нужно.

    Args:
        col: Любая колонка датасета.
        dataset_id: Датасет. По умолчанию — последний использованный.
        bins: Число корзин гистограммы (только для числовых колонок).
        top_n: Сколько категорий показывать (только для категориальных).
    """
    record = store.get(dataset_id)
    return visualization_skill.plot_distribution(
        record.df, col, bins=bins, top_n=top_n, source_label=_label(record)
    )


@tool(tags=("viz",), skill="VisualizationSkill", title="Корреляционный анализ")
def correlation_analysis(
    dataset_id: str | None = None,
    columns: list[str] | None = None,
    method: Literal["pearson", "spearman"] = "pearson",
) -> PlotResult:
    """Строит тепловую карту корреляций между числовыми колонками.

    В выжимке возвращается список сильнейших пар со словесной оценкой
    силы связи. Помните: корреляция не доказывает причинность — в отчёте
    формулируйте это как гипотезу, требующую проверки.

    Args:
        dataset_id: Датасет. По умолчанию — последний использованный.
        columns: Ограничить анализ этими колонками. По умолчанию берутся
            все числовые.
        method: ``pearson`` для линейной связи, ``spearman`` для
            монотонной (устойчив к выбросам).
    """
    record = store.get(dataset_id)
    return visualization_skill.plot_correlation(
        record.df, columns=columns, method=method, source_label=_label(record)
    )


@tool(tags=("viz",), skill="VisualizationSkill", title="Разрез по категориям")
def plot_breakdown(
    dimension: str,
    metric: str,
    dataset_id: str | None = None,
    agg: Literal["sum", "mean", "median", "count"] = "sum",
    top_n: int = 12,
) -> PlotResult:
    """Строит разрез метрики по категориям — продуктам, регионам, сегментам.

    Убыточные категории автоматически окрашиваются в красный, а их список
    попадает в выжимку — это обычно самый ценный материал для рекомендаций.

    Args:
        dimension: Категориальная колонка для группировки
            (``"Region"``, ``"Category"``, ``"Segment"``).
        metric: Числовая метрика (``"Sales"``, ``"Profit"``).
        dataset_id: Датасет. По умолчанию — последний использованный.
        agg: Способ агрегации внутри категории.
        top_n: Сколько категорий показать.
    """
    record = store.get(dataset_id)
    return visualization_skill.plot_breakdown(
        record.df, dimension, metric, agg=agg, top_n=top_n, source_label=_label(record)
    )
