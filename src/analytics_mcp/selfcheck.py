"""Сквозная самопроверка: прогоняет всю цепочку без запуска сервера.

Имитирует то, что делает LLM в диалоге, но детерминированно. Полезно
двумя способами: как smoke-тест перед демонстрацией и как способ
сгенерировать пример отчёта для репозитория.

Запуск::

    python -m analytics_mcp.selfcheck
    python -m analytics_mcp.selfcheck --source superstore_raw
"""

from __future__ import annotations

import argparse
import sys

from analytics_mcp import tools
from analytics_mcp.core.registry import registry
from analytics_mcp.skills.base import skill_registry

NARRATIVE = """\
Продажи демонстрируют устойчивый рост на протяжении всего наблюдаемого периода,
однако прибыль растёт заметно медленнее выручки. Это указывает на снижение
средней рентабельности сделки, а не на проблему со спросом.

Основной источник потерь — сделки с высокой скидкой. Корреляционный анализ
показывает выраженную обратную связь между размером скидки и прибылью:
скидки свыше 30% в среднем уводят сделку в убыток.

Распределение продаж сильно скошено вправо: небольшое число крупных заказов
формирует непропорционально большую долю выручки. Среднее значение поэтому
малоинформативно, ориентироваться следует на медиану."""

RECOMMENDATIONS = [
    "Ввести жёсткий порог согласования для скидок свыше 30% — именно они "
    "формируют основную массу убыточных сделок.",
    "Пересмотреть ассортимент в убыточных подкатегориях: либо поднять цену, "
    "либо вывести позиции из линейки.",
    "Отслеживать медианный чек вместо среднего: распределение скошено, "
    "и среднее завышает типичную сделку.",
    "Усилить складские запасы перед сезонным пиком в конце года.",
]


def main() -> int:
    """Прогоняет полный сценарий анализа и печатает результат."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", default="superstore_raw",
                        help="Источник данных для проверки")
    args = parser.parse_args()

    loaded = tools.load_all()
    print(f"Загружено модулей инструментов: {', '.join(loaded)}")
    print(f"Зарегистрировано: {len(registry)} инструментов, {len(skill_registry)} скиллов\n")

    from analytics_mcp.tools.data_tools import clean_data, describe_data, load_data
    from analytics_mcp.tools.meta_tools import build_report, collect_evidence, suggest_analysis
    from analytics_mcp.tools.plot_tools import (
        correlation_analysis, plot_breakdown, plot_distribution, plot_trend,
    )

    print("[1/7] load_data")
    profile = load_data(args.source)
    print(f"      dataset_id={profile['dataset_id']} "
          f"rows={profile['rows']:,} cols={profile['columns']}")
    for warning in profile["warnings"]:
        print(f"      ⚠ {warning}")
    raw_id = profile["dataset_id"]

    print("\n[2/7] describe_data")
    described = describe_data(raw_id)
    roles = {p["name"]: p["semantic_type"] for p in described["columns_profile"]}
    print(f"      семантические роли: {roles}")

    print("\n[3/7] clean_data")
    cleaned = clean_data(raw_id, outlier_strategy="flag")
    clean_id = cleaned["dataset_id"]
    print(f"      {cleaned['rows_before']:,} → {cleaned['rows_after']:,} строк")
    for action in cleaned["actions"]:
        print(f"      · {action}")

    print("\n[4/7] suggest_analysis")
    plan = suggest_analysis(clean_id)
    for step in plan.steps:
        print(f"      → {step.tool}({_fmt(step.arguments)})")

    print("\n[5/7] построение графиков")
    date_col = plan.detected_roles["date_col"]
    metrics = plan.detected_roles["metrics"]
    dimensions = plan.detected_roles["dimensions"]

    charts = [
        plot_trend(date_col, metrics[0], clean_id, freq="ME"),
        plot_breakdown(dimensions[0], metrics[0], clean_id),
        plot_distribution(metrics[0], clean_id),
        correlation_analysis(clean_id),
    ]
    for chart in charts:
        print(f"      ✓ {chart.kind:13s} {chart.path}")

    print("\n[6/7] collect_evidence")
    evidence = collect_evidence(clean_id)
    totals = evidence.get("totals", {})
    print(f"      метрики: {list(totals)[:5]}")
    if "profit_margin_pct" in totals:
        print(f"      рентабельность: {totals['profit_margin_pct']}%")
    dynamics = evidence.get("time_dynamics", {}).get("by_metric", {})
    for metric, values in list(dynamics.items())[:2]:
        print(f"      {metric}: {values['trend_direction']}, "
              f"изменение {values['change_pct']}%")
    correlations = evidence.get("correlations", {}).get("strongest", [])
    for pair in correlations[:3]:
        print(f"      корреляция {pair['pair']}: {pair['corr']}")

    print("\n[7/7] build_report")
    report = build_report(
        narrative=NARRATIVE,
        recommendations=RECOMMENDATIONS,
        dataset_id=clean_id,
        title="Анализ продаж Superstore",
    )
    print(f"      графиков в отчёте: {report['plots_included']}")
    for key in ("markdown", "html", "pdf"):
        if key in report:
            print(f"      {key:9s} {report[key]['path']}")
    if "pdf_note" in report:
        print(f"      {report['pdf_note']}")

    print("\nСамопроверка пройдена успешно.")
    return 0


def _fmt(arguments: dict) -> str:
    """Компактно печатает аргументы шага плана."""
    return ", ".join(
        f"{k}={v!r}" for k, v in arguments.items() if k != "dataset_id"
    )


if __name__ == "__main__":
    sys.exit(main())
