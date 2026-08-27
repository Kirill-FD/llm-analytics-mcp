"""Модели результатов, общие для всех инструментов.

Ключевой тип — :class:`PlotResult`. Он существует потому, что два транспорта
отдают картинку по-разному: MCP умеет вернуть изображение прямо в диалог
(base64), а REST/OpenAPI — только ссылкой. Инструмент не должен об этом знать,
поэтому он возвращает оба представления, а адаптер транспорта берёт нужное.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class ColumnProfile(BaseModel):
    """Профиль одной колонки — то, по чему LLM выбирает тип анализа."""

    name: str
    dtype: str
    semantic_type: Literal["datetime", "numeric", "categorical", "boolean", "text"]
    missing: int = Field(description="Количество пропусков")
    missing_pct: float = Field(description="Доля пропусков, %")
    unique: int = Field(description="Количество уникальных значений")
    sample_values: list[Any] = Field(default_factory=list)
    stats: dict[str, Any] = Field(
        default_factory=dict,
        description="min/max/mean/median для числовых, top-значения для категориальных",
    )


class DatasetProfile(BaseModel):
    """Структура датасета целиком."""

    dataset_id: str
    source: str
    rows: int
    columns: int
    memory_mb: float
    duplicated_rows: int
    columns_profile: list[ColumnProfile]
    sample: list[dict[str, Any]] = Field(description="Несколько строк для наглядности")
    warnings: list[str] = Field(default_factory=list)


class CleaningReport(BaseModel):
    """Что именно сделал DataCleaningSkill — построчный аудит."""

    dataset_id: str = Field(description="id новой, очищенной версии данных")
    parent_dataset_id: str
    rows_before: int
    rows_after: int
    actions: list[str] = Field(description="Человекочитаемый список выполненных шагов")
    details: dict[str, Any] = Field(default_factory=dict)


class PlotResult(BaseModel):
    """Результат построения графика в двух представлениях сразу."""

    kind: str = Field(description="Тип графика: trend | distribution | correlation | breakdown")
    title: str
    #: PNG в base64 — MCP-транспорт отрисует его прямо в чате.
    png_base64: str = Field(repr=False)
    #: Публичная ссылка — для REST/OpenAPI и для вставки в отчёт.
    url: str
    #: Локальный путь на диске.
    path: str
    #: Числовая выжимка: то, что LLM должна прокомментировать словами.
    summary: dict[str, Any] = Field(default_factory=dict)

    def without_image(self) -> dict[str, Any]:
        """Тот же результат без тяжёлого base64 — для JSON-ответов."""
        return self.model_dump(exclude={"png_base64"})


class AnalysisStep(BaseModel):
    """Один шаг предложенного плана анализа."""

    tool: str
    arguments: dict[str, Any]
    rationale: str


class AnalysisPlan(BaseModel):
    """Результат автоподбора анализа под конкретный датасет."""

    dataset_id: str
    detected_roles: dict[str, Any]
    steps: list[AnalysisStep]
    notes: list[str] = Field(default_factory=list)
