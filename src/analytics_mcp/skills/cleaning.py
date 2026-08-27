"""DataCleaningSkill — предобработка данных с полным аудитом изменений.

Скилл не мутирует исходный датафрейм: он возвращает новую версию и отчёт
о том, что именно было сделано. Отчёт нужен LLM, чтобы честно описать
ограничения анализа в итоговом тексте — «медианой заполнено N значений
прибыли» звучит совсем иначе, чем «данные очищены».
"""

from __future__ import annotations

from typing import Any, Literal

import pandas as pd

from analytics_mcp.skills.base import Skill, skill_registry
from analytics_mcp.skills.loading import classify_column, is_text_dtype

OutlierStrategy = Literal["none", "flag", "clip", "drop"]


class DataCleaningSkill(Skill):
    """Дубликаты, пропуски, нормализация категорий и выбросы."""

    name = "DataCleaningSkill"
    description = (
        "Удаляет дубликаты, заполняет пропуски (медиана/мода), приводит "
        "категории к единому виду и обрабатывает выбросы по правилу IQR."
    )

    def run(
        self,
        df: pd.DataFrame,
        *,
        drop_duplicates: bool = True,
        fill_missing: bool = True,
        normalize_categories: bool = True,
        outlier_strategy: OutlierStrategy = "flag",
        outlier_factor: float = 1.5,
    ) -> tuple[pd.DataFrame, list[str], dict[str, Any]]:
        """Выполняет очистку.

        Args:
            df: Исходные данные.
            drop_duplicates: Удалять ли полные дубликаты строк.
            fill_missing: Заполнять ли пропуски.
            normalize_categories: Приводить ли строковые значения к единому виду.
            outlier_strategy: ``none`` — не трогать, ``flag`` — только пометить
                новой булевой колонкой, ``clip`` — обрезать по границам IQR,
                ``drop`` — удалить строки-выбросы.
            outlier_factor: Множитель межквартильного размаха.

        Returns:
            Кортеж ``(очищенный DataFrame, список действий, детали)``.
        """
        result = df.copy()
        actions: list[str] = []
        details: dict[str, Any] = {}

        if normalize_categories:
            changed = self._normalize_categories(result)
            if changed:
                details["normalized_columns"] = changed
                actions.append(
                    f"Нормализованы категориальные значения "
                    f"(регистр и пробелы) в колонках: {', '.join(changed)}."
                )

        if drop_duplicates:
            before = len(result)
            result = result.drop_duplicates().reset_index(drop=True)
            removed = before - len(result)
            details["duplicates_removed"] = removed
            actions.append(
                f"Удалено дубликатов строк: {removed}."
                if removed
                else "Полных дубликатов не найдено."
            )

        if fill_missing:
            filled = self._fill_missing(result)
            details["missing_filled"] = filled
            total = sum(item["count"] for item in filled.values())
            if total:
                parts = [
                    f"{col} — {item['count']} шт. ({item['method']})"
                    for col, item in filled.items()
                ]
                actions.append(f"Заполнено пропусков: {total}. Детали: {'; '.join(parts)}.")
            else:
                actions.append("Пропусков не обнаружено.")

        if outlier_strategy != "none":
            outliers, rows_removed = self._handle_outliers(
                result, strategy=outlier_strategy, factor=outlier_factor
            )
            if outlier_strategy == "drop":
                result = result.loc[~result.index.isin(rows_removed)].reset_index(drop=True)
            details["outliers"] = outliers
            total_out = sum(outliers.values())
            verb = {
                "flag": "помечено флагом",
                "clip": "обрезано по границам IQR",
                "drop": "удалено",
            }[outlier_strategy]
            actions.append(
                f"Выбросов обнаружено: {total_out} ({verb}). "
                f"Правило: за пределами Q1/Q3 ± {outlier_factor}·IQR."
                if total_out
                else "Выбросов по правилу IQR не обнаружено."
            )

        return result, actions, details

    # ------------------------------------------------------------------

    @staticmethod
    def _normalize_categories(df: pd.DataFrame) -> list[str]:
        """Схлопывает 'West', ' west ' и 'WEST' в одно значение."""
        changed: list[str] = []
        for column in df.columns:
            if not is_text_dtype(df[column]):
                continue
            if classify_column(df[column]) != "categorical":
                continue
            original = df[column]
            cleaned = original.astype("string").str.strip().str.replace(
                r"\s+", " ", regex=True
            )
            # Приводим регистр, только если это реально схлопывает варианты.
            if cleaned.str.lower().nunique() < cleaned.nunique():
                cleaned = cleaned.str.title()
            if not cleaned.equals(original.astype("string")):
                df[column] = cleaned
                changed.append(str(column))
        return changed

    @staticmethod
    def _fill_missing(df: pd.DataFrame) -> dict[str, dict[str, Any]]:
        """Числовые — медианой, категориальные — модой либо 'Unknown'."""
        filled: dict[str, dict[str, Any]] = {}
        for column in df.columns:
            missing = int(df[column].isna().sum())
            if not missing:
                continue

            if pd.api.types.is_numeric_dtype(df[column]):
                value = df[column].median()
                method = f"медиана = {round(float(value), 2)}" if pd.notna(value) else "0"
                df[column] = df[column].fillna(value if pd.notna(value) else 0)
            elif pd.api.types.is_datetime64_any_dtype(df[column]):
                # Даты не выдумываем — пропуски остаются как есть.
                filled[str(column)] = {"count": missing, "method": "оставлено как NaT"}
                continue
            else:
                mode = df[column].mode(dropna=True)
                if not mode.empty:
                    value, method = mode.iloc[0], f"мода = '{mode.iloc[0]}'"
                else:
                    value, method = "Unknown", "константа 'Unknown'"
                df[column] = df[column].fillna(value)

            filled[str(column)] = {"count": missing, "method": method}
        return filled

    @staticmethod
    def _handle_outliers(
        df: pd.DataFrame, *, strategy: OutlierStrategy, factor: float
    ) -> tuple[dict[str, int], set[int]]:
        """Ищет выбросы по IQR и применяет выбранную стратегию."""
        found: dict[str, int] = {}
        rows_to_drop: set[int] = set()

        for column in df.columns:
            if not pd.api.types.is_numeric_dtype(df[column]):
                continue
            if classify_column(df[column]) != "numeric":
                continue

            series = df[column]
            q1, q3 = series.quantile(0.25), series.quantile(0.75)
            iqr = q3 - q1
            if pd.isna(iqr) or iqr == 0:
                continue

            low, high = q1 - factor * iqr, q3 + factor * iqr
            mask = (series < low) | (series > high)
            count = int(mask.sum())
            if not count:
                continue

            found[str(column)] = count
            if strategy == "flag":
                df[f"{column}_is_outlier"] = mask.fillna(False)
            elif strategy == "clip":
                df[column] = series.clip(lower=low, upper=high)
            elif strategy == "drop":
                rows_to_drop.update(df.index[mask].tolist())

        return found, rows_to_drop


cleaning_skill = skill_registry.register(DataCleaningSkill())
