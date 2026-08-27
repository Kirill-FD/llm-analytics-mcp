"""InsightGenerationSkill — сбор фактурной базы для текстового отчёта.

Важное архитектурное решение: скилл **не вызывает никакую LLM**. В выбранном
сценарии (веб-интерфейс) роль генератора текста играет сама модель в чате.
Задача сервера — отдать ей проверяемые числа, а не пересказ.

Разделение ответственности получается чистым:

* детерминированные вычисления делает код — их можно протестировать;
* интерпретацию и формулировки делает модель — это её сильная сторона.

Так исключается класс ошибок, при котором модель «придумывает» статистику.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from analytics_mcp.skills.base import Skill, skill_registry
from analytics_mcp.skills.loading import OUTLIER_FLAG_SUFFIX, classify_column


class InsightGenerationSkill(Skill):
    """Формирует evidence pack — структурированный набор фактов о данных."""

    name = "InsightGenerationSkill"
    description = (
        "Собирает проверяемые факты для отчёта: итоги, динамику, лидеров и "
        "аутсайдеров по разрезам, убыточные сегменты, сильнейшие корреляции, "
        "аномалии. Текстовые формулировки остаются за LLM."
    )

    def run(
        self,
        df: pd.DataFrame,
        *,
        date_col: str | None = None,
        metric_cols: list[str] | None = None,
        dimension_cols: list[str] | None = None,
        max_dimensions: int = 4,
    ) -> dict[str, Any]:
        """Строит evidence pack.

        Args:
            df: Данные (обычно уже очищенные).
            date_col: Колонка с датой. Определяется автоматически, если не задана.
            metric_cols: Числовые метрики. По умолчанию — все числовые.
            dimension_cols: Категориальные разрезы. По умолчанию — с разумной
                кардинальностью (от 2 до 60 уникальных значений).
            max_dimensions: Сколько разрезов включать в отчёт.

        Returns:
            Словарь фактов, пригодный для прямой передачи в LLM.
        """
        roles = detect_roles(df)
        date_col = date_col or roles["date_col"]
        metrics = metric_cols or roles["metrics"]
        dimensions = (dimension_cols or roles["dimensions"])[:max_dimensions]

        evidence: dict[str, Any] = {
            "dataset_shape": {"rows": int(len(df)), "columns": int(df.shape[1])},
            "detected_roles": {
                "date_col": date_col,
                "metrics": metrics,
                "dimensions": dimensions,
            },
            "totals": self._totals(df, metrics),
        }

        if date_col:
            evidence["time_dynamics"] = self._time_dynamics(df, date_col, metrics)

        if dimensions and metrics:
            evidence["breakdowns"] = {
                dimension: self._breakdown(df, dimension, metrics)
                for dimension in dimensions
            }

        if len(metrics) >= 2:
            evidence["correlations"] = self._correlations(df, metrics)

        evidence["anomalies"] = self._anomalies(df, metrics)
        evidence["data_quality"] = self._quality(df)
        return _jsonable(evidence)

    # ------------------------------------------------------------------

    @staticmethod
    def _totals(df: pd.DataFrame, metrics: list[str]) -> dict[str, Any]:
        """Суммарные показатели и производные коэффициенты."""
        totals: dict[str, Any] = {}
        for metric in metrics:
            series = df[metric].dropna()
            if series.empty:
                continue
            totals[metric] = {
                "sum": round(float(series.sum()), 2),
                "mean": round(float(series.mean()), 2),
                "median": round(float(series.median()), 2),
            }

        # Рентабельность — самый ожидаемый производный показатель.
        lower = {m.lower(): m for m in metrics}
        if "profit" in lower and "sales" in lower:
            sales = float(df[lower["sales"]].sum())
            profit = float(df[lower["profit"]].sum())
            if sales:
                totals["profit_margin_pct"] = round(profit / sales * 100, 2)
        return totals

    @staticmethod
    def _time_dynamics(df: pd.DataFrame, date_col: str, metrics: list[str]) -> dict[str, Any]:
        """Помесячная динамика: направление, размах, пики."""
        frame = df[[date_col, *metrics]].dropna(subset=[date_col])
        if frame.empty:
            return {}

        monthly = frame.set_index(date_col).resample("ME")[metrics].sum()
        monthly = monthly[monthly.sum(axis=1) != 0]
        if len(monthly) < 2:
            return {}

        dynamics: dict[str, Any] = {
            "period": {
                "start": str(monthly.index.min().date()),
                "end": str(monthly.index.max().date()),
                "months": int(len(monthly)),
            },
            "by_metric": {},
        }

        for metric in metrics:
            series = monthly[metric]
            x = np.arange(len(series))
            slope = float(np.polyfit(x, series.values.astype(float), 1)[0])
            first, last = float(series.iloc[0]), float(series.iloc[-1])

            # Год к году — если данных хватает.
            yoy = None
            yearly = frame.set_index(date_col).resample("YE")[metric].sum()
            if len(yearly) >= 2 and float(yearly.iloc[-2]):
                yoy = round(
                    (float(yearly.iloc[-1]) - float(yearly.iloc[-2]))
                    / abs(float(yearly.iloc[-2])) * 100, 2
                )

            dynamics["by_metric"][metric] = {
                "trend_direction": "рост" if slope > 0 else "снижение" if slope < 0 else "плато",
                "slope_per_month": round(slope, 2),
                "first_month": round(first, 2),
                "last_month": round(last, 2),
                "change_pct": round((last - first) / abs(first) * 100, 2) if first else None,
                "best_month": {"period": str(series.idxmax().date()),
                               "value": round(float(series.max()), 2)},
                "worst_month": {"period": str(series.idxmin().date()),
                                "value": round(float(series.min()), 2)},
                "volatility_cv": (
                    round(float(series.std() / series.mean()), 3)
                    if float(series.mean()) else None
                ),
                "yoy_change_pct": yoy,
                "monthly_series": {
                    str(idx.date()): round(float(val), 2) for idx, val in series.items()
                },
            }
        return dynamics

    @staticmethod
    def _breakdown(df: pd.DataFrame, dimension: str, metrics: list[str]) -> dict[str, Any]:
        """Лидеры, аутсайдеры, концентрация и убыточные категории."""
        result: dict[str, Any] = {"unique_values": int(df[dimension].nunique())}

        for metric in metrics:
            grouped = df.groupby(df[dimension].astype("string"))[metric].sum()
            grouped = grouped.sort_values(ascending=False)
            if grouped.empty:
                continue

            total = float(grouped.sum())
            top3_share = (
                round(float(grouped.head(3).sum()) / total * 100, 2) if total else None
            )
            negatives = grouped[grouped < 0]

            result[metric] = {
                "top_5": {str(k): round(float(v), 2) for k, v in grouped.head(5).items()},
                "bottom_5": {str(k): round(float(v), 2) for k, v in grouped.tail(5).items()},
                "top_3_concentration_pct": top3_share,
                "negative_categories": {
                    str(k): round(float(v), 2) for k, v in negatives.items()
                },
                "negative_total": round(float(negatives.sum()), 2) if negatives.size else 0.0,
            }
        return result

    @staticmethod
    def _correlations(df: pd.DataFrame, metrics: list[str]) -> dict[str, Any]:
        """Сильнейшие парные связи между метриками."""
        corr = df[metrics].corr(numeric_only=True)
        pairs: list[dict[str, Any]] = []
        for i, left in enumerate(metrics):
            for right in metrics[i + 1:]:
                if left not in corr.columns or right not in corr.columns:
                    continue
                value = corr.loc[left, right]
                if pd.notna(value):
                    pairs.append({
                        "pair": f"{left} ↔ {right}",
                        "corr": round(float(value), 3),
                    })
        pairs.sort(key=lambda p: abs(p["corr"]), reverse=True)
        return {"strongest": pairs[:6]}

    @staticmethod
    def _anomalies(df: pd.DataFrame, metrics: list[str]) -> dict[str, Any]:
        """Выбросы и убыточные строки — то, что стоит проверить вручную."""
        anomalies: dict[str, Any] = {}
        for metric in metrics:
            series = df[metric].dropna()
            if series.empty:
                continue
            q1, q3 = series.quantile(0.25), series.quantile(0.75)
            iqr = q3 - q1
            if iqr == 0 or pd.isna(iqr):
                continue
            mask = (series < q1 - 1.5 * iqr) | (series > q3 + 1.5 * iqr)
            entry: dict[str, Any] = {
                "outlier_count": int(mask.sum()),
                "outlier_pct": round(float(mask.sum()) / len(series) * 100, 2),
                "max_value": round(float(series.max()), 2),
                "min_value": round(float(series.min()), 2),
            }
            negative = int((series < 0).sum())
            if negative:
                entry["negative_rows"] = negative
                entry["negative_sum"] = round(float(series[series < 0].sum()), 2)
            anomalies[metric] = entry
        return anomalies

    @staticmethod
    def _quality(df: pd.DataFrame) -> dict[str, Any]:
        """Остаточные проблемы качества — оговорки для отчёта."""
        missing = df.isna().sum()
        problem_columns = {
            str(col): int(count) for col, count in missing.items() if count
        }
        return {
            "remaining_missing": problem_columns,
            "duplicated_rows": int(df.duplicated().sum()),
            "completeness_pct": round(
                float(df.notna().sum().sum()) / (df.shape[0] * df.shape[1]) * 100, 2
            ),
        }


def detect_roles(df: pd.DataFrame) -> dict[str, Any]:
    """Определяет роли колонок: дата, метрики, разрезы.

    Это тот же механизм, что использует ``suggest_analysis``: сервер сам
    понимает, что в таблице является временной осью, что — измеряемой
    величиной, а что — категорией для разбивки.
    """
    date_candidates: list[str] = []
    metrics: list[str] = []
    dimensions: list[str] = []

    for column in df.columns:
        # Служебные колонки-флаги, созданные очисткой, не являются
        # ни метриками, ни осмысленными разрезами для отчёта.
        if str(column).endswith(OUTLIER_FLAG_SUFFIX):
            continue

        semantic = classify_column(df[column])
        if semantic == "datetime":
            date_candidates.append(str(column))
        elif semantic == "numeric":
            metrics.append(str(column))
        elif semantic in ("categorical", "boolean"):
            unique = df[column].nunique(dropna=True)
            if 2 <= unique <= 60:
                dimensions.append(str(column))

    # Разрезы сортируем от крупных к мелким: так отчёт читается логичнее.
    dimensions.sort(key=lambda c: df[c].nunique(dropna=True))

    # Метрики приоритизируем по «бизнесовости» имени.
    priority = ("sales", "revenue", "profit", "quantity", "amount", "продаж", "прибыл")
    metrics.sort(key=lambda c: (
        min((priority.index(p) for p in priority if p in c.lower()), default=len(priority)),
        c.lower(),
    ))

    return {
        "date_col": date_candidates[0] if date_candidates else None,
        "date_candidates": date_candidates,
        "metrics": metrics,
        "dimensions": dimensions,
    }


def _jsonable(value: Any) -> Any:
    """Рекурсивно приводит numpy/pandas-типы к чистому JSON."""
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating,)):
        return round(float(value), 4)
    if isinstance(value, (np.bool_,)):
        return bool(value)
    if isinstance(value, pd.Timestamp):
        return str(value.date())
    if value is not None and not isinstance(value, (str, int, float, bool)):
        try:
            if pd.isna(value):
                return None
        except (TypeError, ValueError):
            pass
    return value


insight_skill = skill_registry.register(InsightGenerationSkill())
