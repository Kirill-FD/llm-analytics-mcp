"""VisualizationSkill — построение графиков.

Каждый метод возвращает :class:`PlotResult`, то есть картинку сразу в двух
представлениях (base64 и ссылка) плюс числовую выжимку. Выжимка важна не
меньше картинки: LLM не «видит» PNG в достаточных деталях, чтобы делать
количественные утверждения, поэтому все числа для текста отчёта отдаются
отдельно и явно.
"""

from __future__ import annotations

from typing import Any, Literal

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from analytics_mcp.core.errors import ColumnNotFoundError, InvalidArgumentError
from analytics_mcp.core.models import PlotResult
from analytics_mcp.rendering import theme
from analytics_mcp.rendering.artifacts import save_figure
from analytics_mcp.skills.base import Skill, skill_registry
from analytics_mcp.skills.loading import classify_column

Aggregation = Literal["sum", "mean", "median", "count"]

#: Понятные человеку названия периодов ресемплинга.
FREQ_LABELS: dict[str, str] = {
    "D": "по дням",
    "W": "по неделям",
    "ME": "по месяцам",
    "M": "по месяцам",
    "QE": "по кварталам",
    "Q": "по кварталам",
    "YE": "по годам",
    "Y": "по годам",
}


class VisualizationSkill(Skill):
    """Тренд, распределение, корреляции и разрез по категориям."""

    name = "VisualizationSkill"
    description = (
        "Строит линейный тренд по времени, гистограмму/бар-чарт распределения, "
        "тепловую карту корреляций и разрез метрики по категориям."
    )

    def run(self, kind: str, **kwargs: Any) -> PlotResult:
        """Диспетчер: вызывает нужный метод по имени типа графика."""
        method = getattr(self, f"plot_{kind}", None)
        if method is None:
            raise InvalidArgumentError(
                f"Неизвестный тип графика '{kind}'. "
                f"Доступно: trend, distribution, correlation, breakdown."
            )
        return method(**kwargs)

    # ------------------------------------------------------------------
    # 1. Динамика во времени
    # ------------------------------------------------------------------

    def plot_trend(
        self,
        df: pd.DataFrame,
        x_col: str,
        y_col: str,
        *,
        freq: str = "ME",
        agg: Aggregation = "sum",
        rolling: int | None = 3,
        source_label: str = "",
    ) -> PlotResult:
        """Линейный график динамики метрики во времени."""
        _require(df, x_col)
        _require(df, y_col)

        series = df[[x_col, y_col]].dropna()
        if not pd.api.types.is_datetime64_any_dtype(series[x_col]):
            series[x_col] = pd.to_datetime(series[x_col], errors="coerce", format="mixed")
            series = series.dropna(subset=[x_col])

        if series.empty:
            raise InvalidArgumentError(
                f"После удаления пропусков в '{x_col}'/'{y_col}' не осталось данных."
            )

        grouped = (
            series.set_index(x_col)[y_col].resample(freq).agg(agg).dropna()
        )
        if len(grouped) < 2:
            raise InvalidArgumentError(
                f"Слишком мало точек для тренда при частоте '{freq}'. "
                f"Попробуйте более мелкий период, например 'W' или 'D'."
            )

        fig, ax = plt.subplots(figsize=(11, 5))
        ax.plot(
            grouped.index, grouped.values,
            marker="o", markersize=4, linewidth=2,
            color=theme.PALETTE[0], label=f"{agg}({y_col})",
        )
        ax.fill_between(grouped.index, grouped.values, alpha=0.12, color=theme.PALETTE[0])

        if rolling and len(grouped) >= rolling:
            smoothed = grouped.rolling(rolling, min_periods=1).mean()
            ax.plot(
                smoothed.index, smoothed.values,
                linewidth=2, linestyle="--", color=theme.PALETTE[1],
                label=f"Скользящее среднее ({rolling})",
            )

        # Линия линейного тренда — даёт LLM основание говорить о направлении.
        x_numeric = np.arange(len(grouped))
        slope, intercept = np.polyfit(x_numeric, grouped.values.astype(float), 1)
        ax.plot(
            grouped.index, slope * x_numeric + intercept,
            linewidth=1.4, color=theme.MUTED, alpha=0.9, label="Линейный тренд",
        )

        ax.set_xlabel(x_col)
        ax.set_ylabel(f"{y_col} ({agg})")
        ax.yaxis.set_major_formatter(
            theme.value_formatter(y_col, float(np.abs(grouped.values).max()))
        )
        ax.legend(loc="upper left", ncols=3)

        first, last = float(grouped.iloc[0]), float(grouped.iloc[-1])
        change_pct = ((last - first) / abs(first) * 100) if first else None

        period = FREQ_LABELS.get(freq, freq)
        theme.finalize(
            fig,
            title=f"Динамика: {y_col} {period}",
            subtitle=(
                f"Период {grouped.index.min():%b %Y} — {grouped.index.max():%b %Y} · "
                f"агрегация: {agg} · точек: {len(grouped)}"
            ),
            source=source_label,
        )

        png, url, path = save_figure(fig, f"trend-{y_col}")
        return PlotResult(
            kind="trend",
            title=f"Динамика {y_col} {period}",
            png_base64=png,
            url=url,
            path=path,
            summary={
                "points": len(grouped),
                "period_start": str(grouped.index.min().date()),
                "period_end": str(grouped.index.max().date()),
                "first_value": round(first, 2),
                "last_value": round(last, 2),
                "total": round(float(grouped.sum()), 2),
                "peak": {
                    "period": str(grouped.idxmax().date()),
                    "value": round(float(grouped.max()), 2),
                },
                "trough": {
                    "period": str(grouped.idxmin().date()),
                    "value": round(float(grouped.min()), 2),
                },
                "change_pct": round(change_pct, 2) if change_pct is not None else None,
                "trend_direction": "рост" if slope > 0 else "снижение" if slope < 0 else "плато",
                "slope_per_period": round(float(slope), 2),
            },
        )

    # ------------------------------------------------------------------
    # 2. Распределение
    # ------------------------------------------------------------------

    def plot_distribution(
        self,
        df: pd.DataFrame,
        col: str,
        *,
        bins: int = 30,
        top_n: int = 12,
        source_label: str = "",
    ) -> PlotResult:
        """Гистограмма для числовых колонок, бар-чарт для категориальных.

        Тип графика выбирается автоматически по семантике колонки — одна из
        «фич автоматизации», заявленных в задании.
        """
        _require(df, col)
        series = df[col].dropna()
        if series.empty:
            raise InvalidArgumentError(f"Колонка '{col}' не содержит непустых значений.")

        semantic = classify_column(df[col])

        if semantic == "numeric":
            return self._numeric_distribution(series, col, bins, source_label)
        return self._categorical_distribution(series, col, top_n, source_label)

    def _numeric_distribution(
        self, series: pd.Series, col: str, bins: int, source_label: str
    ) -> PlotResult:
        """Гистограмма + боксплот на одной фигуре."""
        # Единичные экстремальные значения схлопывают всю гистограмму в один
        # столбец у нуля. Поэтому область отображения ограничивается 99-м
        # перцентилем, а число отсечённых наблюдений выносится в подзаголовок.
        # Статистики при этом считаются по полному ряду — данные не теряются.
        upper = float(series.quantile(0.99))
        lower = float(series.min())
        clipped = int((series > upper).sum())
        visible = series[series <= upper] if clipped else series

        fig, (ax_hist, ax_box) = plt.subplots(
            2, 1, figsize=(11, 5.6), sharex=True,
            gridspec_kw={"height_ratios": [4, 1], "hspace": 0.08},
        )

        ax_hist.hist(visible, bins=bins, range=(lower, upper),
                     color=theme.PALETTE[0], alpha=0.85, edgecolor="white")
        mean_v, median_v = float(series.mean()), float(series.median())
        ax_hist.axvline(mean_v, color=theme.PALETTE[1], linewidth=2,
                        label=f"Среднее = {mean_v:,.1f}")
        ax_hist.axvline(median_v, color=theme.POSITIVE, linewidth=2, linestyle="--",
                        label=f"Медиана = {median_v:,.1f}")
        ax_hist.set_ylabel("Частота")
        ax_hist.legend(loc="upper right")

        ax_box.boxplot(
            visible, vert=False, widths=0.55, patch_artist=True,
            boxprops={"facecolor": theme.PALETTE[2], "alpha": 0.7,
                      "edgecolor": theme.PALETTE[0]},
            medianprops={"color": theme.PALETTE[1], "linewidth": 2},
            flierprops={"marker": "o", "markersize": 3,
                        "markerfacecolor": theme.NEGATIVE, "alpha": 0.4},
        )
        ax_box.set_yticks([])
        ax_box.set_xlabel(col)
        ax_box.grid(axis="y", visible=False)

        skew = float(series.skew())
        shape = "правосторонняя асимметрия" if skew > 0.5 else (
            "левосторонняя асимметрия" if skew < -0.5 else "близко к симметричному"
        )

        subtitle = f"Наблюдений: {len(series):,} · асимметрия: {skew:.2f} ({shape})"
        if clipped:
            subtitle += (
                f" · шкала обрезана по 99-му перцентилю "
                f"({clipped} значений выше {upper:,.0f} вне области)"
            )

        theme.finalize(
            fig,
            title=f"Распределение: {col}",
            subtitle=subtitle,
            source=source_label,
        )

        png, url, path = save_figure(fig, f"dist-{col}")
        q1, q3 = float(series.quantile(0.25)), float(series.quantile(0.75))
        iqr = q3 - q1
        outliers = int(((series < q1 - 1.5 * iqr) | (series > q3 + 1.5 * iqr)).sum())

        return PlotResult(
            kind="distribution",
            title=f"Распределение {col}",
            png_base64=png, url=url, path=path,
            summary={
                "column": col, "type": "numeric", "count": int(len(series)),
                "mean": round(mean_v, 2), "median": round(median_v, 2),
                "std": round(float(series.std()), 2),
                "min": round(float(series.min()), 2), "max": round(float(series.max()), 2),
                "q1": round(q1, 2), "q3": round(q3, 2),
                "skew": round(skew, 3), "shape": shape,
                "display_clipped_above": round(upper, 2) if clipped else None,
                "display_clipped_count": clipped,
                "outliers_iqr": outliers,
                "negative_values": int((series < 0).sum()),
            },
        )

    def _categorical_distribution(
        self, series: pd.Series, col: str, top_n: int, source_label: str
    ) -> PlotResult:
        """Горизонтальный бар-чарт по частоте категорий."""
        counts = series.astype("string").value_counts()
        shown = counts.head(top_n).iloc[::-1]

        fig, ax = plt.subplots(figsize=(11, max(3.4, 0.42 * len(shown) + 1.6)))
        bars = ax.barh(shown.index.astype(str), shown.values,
                       color=theme.PALETTE[0], alpha=0.88, height=0.68)
        bars[-1].set_color(theme.PALETTE[1])  # самая частая категория

        total = int(counts.sum())
        for bar, value in zip(bars, shown.values):
            ax.text(
                bar.get_width() * 1.01, bar.get_y() + bar.get_height() / 2,
                f"{int(value):,} ({value / total * 100:.1f}%)",
                va="center", fontsize=9, color=theme.MUTED,
            )

        ax.set_xlabel("Количество записей")
        ax.set_xlim(0, float(shown.max()) * 1.18)
        ax.grid(axis="y", visible=False)

        theme.finalize(
            fig,
            title=f"Распределение по категориям: {col}",
            subtitle=(
                f"Показано {len(shown)} из {counts.size} уникальных значений · "
                f"всего записей: {total:,}"
            ),
            source=source_label,
        )

        png, url, path = save_figure(fig, f"dist-{col}")
        return PlotResult(
            kind="distribution",
            title=f"Распределение {col}",
            png_base64=png, url=url, path=path,
            summary={
                "column": col, "type": "categorical",
                "unique": int(counts.size), "total": total,
                "top": {str(k): int(v) for k, v in counts.head(top_n).items()},
                "top_share_pct": round(float(counts.iloc[0]) / total * 100, 2),
            },
        )

    # ------------------------------------------------------------------
    # 3. Корреляции
    # ------------------------------------------------------------------

    def plot_correlation(
        self,
        df: pd.DataFrame,
        *,
        columns: list[str] | None = None,
        method: Literal["pearson", "spearman"] = "pearson",
        source_label: str = "",
    ) -> PlotResult:
        """Тепловая карта корреляций между числовыми колонками."""
        numeric = [c for c in df.columns if classify_column(df[c]) == "numeric"]
        if columns:
            for column in columns:
                _require(df, column)
            numeric = [c for c in columns if c in numeric] or columns

        if len(numeric) < 2:
            raise InvalidArgumentError(
                f"Для корреляционного анализа нужно минимум 2 числовые колонки, "
                f"найдено: {len(numeric)}. Доступные числовые: {', '.join(numeric) or 'нет'}."
            )

        corr = df[numeric].corr(method=method)
        size = max(5.0, 0.95 * len(numeric) + 2.4)
        fig, ax = plt.subplots(figsize=(size, size * 0.82))

        image = ax.imshow(corr.values, cmap="RdBu_r", vmin=-1, vmax=1, aspect="auto")

        ax.set_xticks(range(len(numeric)), numeric, rotation=35, ha="right")
        ax.set_yticks(range(len(numeric)), numeric)
        ax.grid(visible=False)

        for i in range(len(numeric)):
            for j in range(len(numeric)):
                value = corr.values[i, j]
                ax.text(
                    j, i, f"{value:.2f}", ha="center", va="center", fontsize=9.5,
                    color="white" if abs(value) > 0.55 else theme.TEXT,
                    fontweight="bold" if i != j and abs(value) > 0.5 else "normal",
                )

        fig.colorbar(image, ax=ax, shrink=0.75, label="Коэффициент корреляции")

        # Самые сильные связи — готовый материал для выводов LLM.
        pairs: list[dict[str, Any]] = []
        for i in range(len(numeric)):
            for j in range(i + 1, len(numeric)):
                value = corr.values[i, j]
                if not np.isnan(value):
                    pairs.append({
                        "x": numeric[i], "y": numeric[j],
                        "corr": round(float(value), 3),
                        "strength": _strength(value),
                    })
        pairs.sort(key=lambda p: abs(p["corr"]), reverse=True)

        theme.finalize(
            fig,
            title="Корреляционная матрица",
            subtitle=f"Метод: {method} · колонок: {len(numeric)}",
            source=source_label,
        )

        png, url, path = save_figure(fig, "correlation-matrix")
        return PlotResult(
            kind="correlation",
            title="Корреляционная матрица",
            png_base64=png, url=url, path=path,
            summary={
                "method": method, "columns": numeric,
                "top_pairs": pairs[:6],
                "matrix": {c: {k: round(float(v), 3) for k, v in corr[c].items()} for c in numeric},
            },
        )

    # ------------------------------------------------------------------
    # 4. Разрез по категориям
    # ------------------------------------------------------------------

    def plot_breakdown(
        self,
        df: pd.DataFrame,
        dimension: str,
        metric: str,
        *,
        agg: Aggregation = "sum",
        top_n: int = 12,
        source_label: str = "",
    ) -> PlotResult:
        """Бар-чарт метрики в разрезе категории (продукты, регионы и т.п.)."""
        _require(df, dimension)
        _require(df, metric)

        grouped = (
            df.groupby(df[dimension].astype("string"), dropna=True)[metric]
            .agg(agg)
            .sort_values(ascending=False)
        )
        if grouped.empty:
            raise InvalidArgumentError(f"Группировка по '{dimension}' не дала результатов.")

        shown = grouped.head(top_n).iloc[::-1]
        colors = [theme.NEGATIVE if v < 0 else theme.PALETTE[0] for v in shown.values]

        fig, ax = plt.subplots(figsize=(11, max(3.4, 0.44 * len(shown) + 1.7)))
        bars = ax.barh(shown.index.astype(str), shown.values, color=colors,
                       alpha=0.9, height=0.68)

        offset = float(np.abs(shown.values).max()) * 0.015
        for bar, value in zip(bars, shown.values):
            ax.text(
                bar.get_width() + (offset if value >= 0 else -offset),
                bar.get_y() + bar.get_height() / 2,
                theme.format_value(metric, float(value), float(np.abs(shown.values).max())),
                va="center", ha="left" if value >= 0 else "right",
                fontsize=9, color=theme.MUTED,
            )

        if (shown.values < 0).any():
            ax.axvline(0, color=theme.TEXT, linewidth=1)

        ax.set_xlabel(f"{metric} ({agg})")
        ax.xaxis.set_major_formatter(
            theme.value_formatter(metric, float(np.abs(shown.values).max()))
        )
        ax.grid(axis="y", visible=False)
        margin = float(np.abs(shown.values).max()) * 0.22
        ax.set_xlim(min(0, float(shown.min()) - margin), max(0, float(shown.max()) + margin))

        total = float(grouped.sum())
        negatives = grouped[grouped < 0]

        theme.finalize(
            fig,
            title=f"{metric} в разрезе «{dimension}»",
            subtitle=(
                f"Топ-{len(shown)} из {grouped.size} значений · агрегация: {agg}"
                + (f" · убыточных категорий: {negatives.size}" if negatives.size else "")
            ),
            source=source_label,
        )

        png, url, path = save_figure(fig, f"breakdown-{dimension}-{metric}")
        top_share = float(grouped.iloc[0]) / total * 100 if total else None

        return PlotResult(
            kind="breakdown",
            title=f"{metric} по {dimension}",
            png_base64=png, url=url, path=path,
            summary={
                "dimension": dimension, "metric": metric, "agg": agg,
                "categories": int(grouped.size),
                "total": round(total, 2),
                "leader": {"name": str(grouped.index[0]),
                           "value": round(float(grouped.iloc[0]), 2),
                           "share_pct": round(top_share, 2) if top_share else None},
                "laggard": {"name": str(grouped.index[-1]),
                            "value": round(float(grouped.iloc[-1]), 2)},
                "top": {str(k): round(float(v), 2) for k, v in grouped.head(top_n).items()},
                "negative_categories": {
                    str(k): round(float(v), 2) for k, v in negatives.items()
                },
            },
        )


def _require(df: pd.DataFrame, column: str) -> None:
    """Проверяет наличие колонки с понятной LLM ошибкой."""
    if column not in df.columns:
        raise ColumnNotFoundError(column, list(df.columns))


def _strength(value: float) -> str:
    """Словесная оценка силы связи."""
    magnitude = abs(value)
    if magnitude >= 0.7:
        label = "сильная"
    elif magnitude >= 0.4:
        label = "умеренная"
    elif magnitude >= 0.2:
        label = "слабая"
    else:
        label = "практически отсутствует"
    direction = "прямая" if value > 0 else "обратная"
    return f"{label} {direction}" if magnitude >= 0.2 else label


visualization_skill = skill_registry.register(VisualizationSkill())
