"""Мета-инструменты: автоподбор анализа, сбор фактов, сборка отчёта.

Эти три инструмента отличают систему от простого набора функций рисования.
``suggest_analysis`` даёт LLM план, ``collect_evidence`` — фактуру для текста,
``build_report`` — готовый документ. Именно они закрывают критерий
«Креативность» и делают цепочку вызовов осмысленной.
"""

from __future__ import annotations

from typing import Any

from analytics_mcp.core.datasets import store
from analytics_mcp.core.models import AnalysisPlan, AnalysisStep, PlotResult
from analytics_mcp.core.registry import registry, tool
from analytics_mcp.skills.base import skill_registry
from analytics_mcp.skills.insight import detect_roles, insight_skill
from analytics_mcp.skills.reporting import reporting_skill
from analytics_mcp.skills.visualization import visualization_skill


@tool(tags=("meta",), skill="InsightGenerationSkill", title="Предложить план анализа")
def suggest_analysis(dataset_id: str | None = None, max_steps: int = 6) -> AnalysisPlan:
    """Анализирует структуру данных и предлагает конкретный план работы.

    Сервер сам определяет, какая колонка является временной осью, какие —
    метриками, а какие — категориальными разрезами, и на основе этого
    формирует список вызовов с готовыми аргументами.

    Вызовите этот инструмент после загрузки данных: он экономит шаги и
    страхует от построения бессмысленных графиков (например, гистограммы
    по идентификатору заказа).

    Args:
        dataset_id: Датасет. По умолчанию — последний использованный.
        max_steps: Максимальное число шагов в плане.

    Returns:
        План: определённые роли колонок и последовательность вызовов
        инструментов с аргументами и обоснованием каждого шага.
    """
    record = store.get(dataset_id)
    df = record.df
    roles = detect_roles(df)
    steps: list[AnalysisStep] = []
    notes: list[str] = []

    date_col = roles["date_col"]
    metrics: list[str] = roles["metrics"]
    dimensions: list[str] = roles["dimensions"]

    # 1. Динамика главной метрики во времени.
    if date_col and metrics:
        span_days = 0
        valid = df[date_col].dropna()
        if not valid.empty:
            span_days = (valid.max() - valid.min()).days
        freq = "ME" if span_days > 200 else "W" if span_days > 30 else "D"
        steps.append(AnalysisStep(
            tool="plot_trend",
            arguments={"x_col": date_col, "y_col": metrics[0],
                       "freq": freq, "agg": "sum",
                       "dataset_id": record.dataset_id},
            rationale=(
                f"Есть временная ось '{date_col}' с охватом {span_days} дней — "
                f"динамика покажет тренд и сезонность метрики '{metrics[0]}'."
            ),
        ))
    elif not date_col:
        notes.append("Колонка с датой не найдена — анализ динамики недоступен.")

    # 2. Разрезы по категориям.
    for dimension in dimensions[:2]:
        if not metrics:
            break
        steps.append(AnalysisStep(
            tool="plot_breakdown",
            arguments={"dimension": dimension, "metric": metrics[0],
                       "agg": "sum", "dataset_id": record.dataset_id},
            rationale=(
                f"'{dimension}' содержит {df[dimension].nunique()} категорий — "
                f"подходит для сравнения вклада в '{metrics[0]}'."
            ),
        ))

    # 3. Прибыльность в разрезе — если есть метрика прибыли.
    profit = next((m for m in metrics if "profit" in m.lower() or "прибыл" in m.lower()), None)
    if profit and dimensions:
        steps.append(AnalysisStep(
            tool="plot_breakdown",
            arguments={"dimension": dimensions[0], "metric": profit,
                       "agg": "sum", "dataset_id": record.dataset_id},
            rationale=(
                f"Отдельный разрез по '{profit}' выявит убыточные категории — "
                f"это обычно самый ценный материал для рекомендаций."
            ),
        ))

    # 4. Распределение основной метрики.
    if metrics:
        steps.append(AnalysisStep(
            tool="plot_distribution",
            arguments={"col": metrics[0], "dataset_id": record.dataset_id},
            rationale=(
                f"Распределение '{metrics[0]}' покажет асимметрию и выбросы, "
                f"которые искажают средние значения."
            ),
        ))

    # 5. Корреляции.
    if len(metrics) >= 2:
        steps.append(AnalysisStep(
            tool="correlation_analysis",
            arguments={"method": "pearson", "dataset_id": record.dataset_id},
            rationale=(
                f"Числовых метрик {len(metrics)} — матрица корреляций выявит "
                f"взаимосвязи, в том числе неочевидные."
            ),
        ))

    if not metrics:
        notes.append("Числовых метрик не найдено — проверьте типы колонок через describe_data.")

    return AnalysisPlan(
        dataset_id=record.dataset_id,
        detected_roles=roles,
        steps=steps[:max_steps],
        notes=notes or ["План носит рекомендательный характер: "
                        "аргументы можно менять под задачу пользователя."],
    )


@tool(tags=("meta",), skill="InsightGenerationSkill", title="Собрать факты для выводов")
def collect_evidence(
    dataset_id: str | None = None,
    date_col: str | None = None,
    metric_cols: list[str] | None = None,
    dimension_cols: list[str] | None = None,
) -> dict[str, Any]:
    """Собирает проверяемые числовые факты для текстового отчёта.

    Возвращает итоги, помесячную динамику с направлением тренда и
    изменением год к году, лидеров и аутсайдеров по каждому разрезу,
    убыточные категории, сильнейшие корреляции, аномалии и оценку
    качества данных.

    Используйте эти числа при написании выводов. Не оценивайте значения
    по картинкам графиков — берите их отсюда.

    Args:
        dataset_id: Датасет. По умолчанию — последний использованный.
        date_col: Временная ось. Определяется автоматически, если не задана.
        metric_cols: Метрики для анализа. По умолчанию — все числовые.
        dimension_cols: Категориальные разрезы. По умолчанию — подходящие
            по кардинальности.
    """
    record = store.get(dataset_id)
    evidence = insight_skill.run(
        record.df,
        date_col=date_col,
        metric_cols=metric_cols,
        dimension_cols=dimension_cols,
    )
    evidence["dataset_id"] = record.dataset_id
    if record.extra.get("cleaning_actions"):
        evidence["cleaning_actions"] = record.extra["cleaning_actions"]
    return evidence


@tool(
    tags=("meta",),
    skill="ReportingSkill",
    title="Собрать итоговый отчёт",
    read_only=False,
    idempotent=False,
)
def build_report(
    narrative: str,
    recommendations: list[str],
    dataset_id: str | None = None,
    title: str = "Аналитический отчёт",
    include_plots: bool = True,
) -> dict[str, Any]:
    """Собирает итоговый отчёт в форматах Markdown, HTML и PDF.

    Вызывайте этот инструмент последним, когда графики построены и выводы
    сформулированы. Если ``include_plots=True``, недостающие графики будут
    построены автоматически по плану из ``suggest_analysis``.

    Args:
        narrative: Связный текст выводов, который вы написали на основе
            фактов из ``collect_evidence``. Несколько абзацев.
        recommendations: Список конкретных практических рекомендаций.
        dataset_id: Датасет. По умолчанию — последний использованный.
        title: Заголовок документа.
        include_plots: Построить и вложить графики в отчёт.

    Returns:
        Ссылки и локальные пути к сгенерированным файлам отчёта.
    """
    record = store.get(dataset_id)
    evidence = insight_skill.run(record.df)
    plots: list[PlotResult] = []

    if include_plots:
        plan = suggest_analysis(record.dataset_id)
        label = f"analytics_mcp · {record.dataset_id}"
        for step in plan.steps:
            arguments = {k: v for k, v in step.arguments.items() if k != "dataset_id"}
            try:
                if step.tool == "plot_trend":
                    plots.append(visualization_skill.plot_trend(
                        record.df, source_label=label, **arguments))
                elif step.tool == "plot_breakdown":
                    plots.append(visualization_skill.plot_breakdown(
                        record.df, source_label=label, **arguments))
                elif step.tool == "plot_distribution":
                    plots.append(visualization_skill.plot_distribution(
                        record.df, source_label=label, **arguments))
                elif step.tool == "correlation_analysis":
                    plots.append(visualization_skill.plot_correlation(
                        record.df, source_label=label, **arguments))
            except Exception:  # noqa: BLE001 — один неудачный график не рушит отчёт
                continue

    outputs = reporting_skill.run(
        title=title,
        plots=plots,
        evidence=evidence,
        narrative=narrative,
        recommendations=recommendations,
        cleaning_actions=record.extra.get("cleaning_actions", []),
    )

    return {
        "dataset_id": record.dataset_id,
        "plots_included": len(plots),
        **outputs,
        "hint": "Покажите пользователю ссылку на HTML- или PDF-версию отчёта.",
    }


@tool(tags=("meta",), title="Описание системы")
def describe_system() -> dict[str, Any]:
    """Возвращает состав сервера: зарегистрированные скиллы и инструменты.

    Полезно для проверки интеграции и для демонстрации архитектуры:
    список формируется динамически из реестров, а не задан вручную.
    """
    return {
        "skills": [
            {**skill.info(), "class": type(skill).__name__}
            for skill in skill_registry.all()
        ],
        "tools": [
            {
                "name": spec.name,
                "title": spec.title,
                "skill": spec.skill,
                "tags": list(spec.tags),
                "read_only": spec.read_only,
            }
            for spec in registry.all()
        ],
        "counts": {"skills": len(skill_registry), "tools": len(registry)},
    }
