"""Инструменты работы с данными: каталог, загрузка, описание, очистка.

Все функции здесь — тонкие обёртки над скиллами. Их задача: разобрать
аргументы, достать датасет из хранилища и привести результат к JSON.
Вся содержательная логика живёт в ``analytics_mcp.skills``.
"""

from __future__ import annotations

from typing import Any, Literal

from analytics_mcp.config import DATA_DIR
from analytics_mcp.core.datasets import store
from analytics_mcp.core.registry import tool
from analytics_mcp.skills.cleaning import cleaning_skill
from analytics_mcp.skills.loading import READERS, loading_skill


@tool(tags=("data",), skill="—", title="Список доступных данных")
def list_datasets() -> dict[str, Any]:
    """Показывает, какие данные доступны для анализа.

    Возвращает два списка: файлы в каталоге сервера, готовые к загрузке,
    и датасеты, уже загруженные в память в текущей сессии.

    Вызывайте этот инструмент первым, если пользователь не указал источник
    данных явно.
    """
    catalog = sorted(
        (
            {
                "name": path.stem,
                "file": path.name,
                "size_mb": round(path.stat().st_size / 1024**2, 2),
            }
            for path in DATA_DIR.glob("*")
            if path.suffix.lower() in READERS
        ),
        # Словари неупорядочиваемы — сортируем явно по имени файла.
        key=lambda item: item["name"],
    ) if DATA_DIR.exists() else []

    return {
        "catalog": catalog,
        "loaded": [record.summary() for record in store.list()],
        "hint": (
            "Передайте поле 'name' из catalog в load_data. "
            "Также load_data принимает локальный путь или HTTP(S)-ссылку."
        ),
    }


@tool(tags=("data",), skill="DataLoadingSkill", title="Загрузить данные")
def load_data(source: str) -> dict[str, Any]:
    """Загружает набор данных и возвращает его профиль.

    Args:
        source: Что загружать. Варианты:
            имя из каталога (``"superstore_raw"``), путь к локальному файлу
            (``"./data/sales.csv"``) или HTTP(S)-ссылка на файл.
            Поддерживаются форматы: CSV, TSV, Excel, JSON, Parquet.

    Returns:
        Профиль датасета: ``dataset_id`` для последующих вызовов, размер,
        типы и семантические роли колонок, доля пропусков, число дубликатов,
        несколько строк-примеров и список замеченных проблем.
    """
    df, resolved = loading_skill.run(source)
    record = store.put(df, source=resolved, note=f"Загружено из {source}")
    profile = loading_skill.profile(df, record.dataset_id, resolved)

    return {
        **profile.model_dump(),
        "next_steps": (
            "Если в warnings есть проблемы — вызовите clean_data. "
            "Затем suggest_analysis подскажет, какие графики имеют смысл."
        ),
    }


@tool(tags=("data",), skill="DataLoadingSkill", title="Описать структуру данных")
def describe_data(dataset_id: str | None = None) -> dict[str, Any]:
    """Возвращает структуру и базовую статистику загруженного датасета.

    Ответ сознательно компактный: вместо полного ``describe()`` по всем
    колонкам отдаются семантические типы, доли пропусков и ключевые
    статистики — этого достаточно для выбора анализа и не переполняет
    контекст модели.

    Args:
        dataset_id: Идентификатор датасета. Если не указан, берётся
            последний использованный.
    """
    record = store.get(dataset_id)
    profile = loading_skill.profile(record.df, record.dataset_id, record.source)
    return {**profile.model_dump(), "note": record.note, "parent_id": record.parent_id}


@tool(
    tags=("data",),
    skill="DataCleaningSkill",
    title="Очистить данные",
    read_only=False,
    idempotent=False,
)
def clean_data(
    dataset_id: str | None = None,
    drop_duplicates: bool = True,
    fill_missing: bool = True,
    normalize_categories: bool = True,
    outlier_strategy: Literal["none", "flag", "clip", "drop"] = "flag",
    outlier_factor: float = 1.5,
) -> dict[str, Any]:
    """Очищает данные и создаёт новую версию датасета.

    Исходные данные не изменяются: результат сохраняется под новым
    ``dataset_id`` со ссылкой на родителя. Это позволяет сравнить «до»
    и «после» и честно описать обработку в отчёте.

    Args:
        dataset_id: Что чистить. По умолчанию — последний датасет.
        drop_duplicates: Удалять полные дубликаты строк.
        fill_missing: Заполнять пропуски (числовые — медианой,
            категориальные — модой).
        normalize_categories: Приводить строковые категории к единому виду
            (убрать лишние пробелы, схлопнуть регистр).
        outlier_strategy: Что делать с выбросами по правилу IQR:
            ``none`` — ничего, ``flag`` — добавить колонку-признак
            (безопасный вариант по умолчанию), ``clip`` — обрезать по
            границам, ``drop`` — удалить строки.
        outlier_factor: Множитель межквартильного размаха. Стандарт — 1.5.

    Returns:
        Отчёт об очистке: новый ``dataset_id``, число строк до и после
        и построчный список выполненных действий.
    """
    record = store.get(dataset_id)
    cleaned, actions, details = cleaning_skill.run(
        record.df,
        drop_duplicates=drop_duplicates,
        fill_missing=fill_missing,
        normalize_categories=normalize_categories,
        outlier_strategy=outlier_strategy,
        outlier_factor=outlier_factor,
    )

    new_record = store.put(
        cleaned,
        source=record.source,
        note="Очищено DataCleaningSkill",
        parent_id=record.dataset_id,
        extra={"cleaning_actions": actions},
    )

    return {
        "dataset_id": new_record.dataset_id,
        "parent_dataset_id": record.dataset_id,
        "rows_before": int(len(record.df)),
        "rows_after": int(len(cleaned)),
        "columns_after": int(cleaned.shape[1]),
        "actions": actions,
        "details": details,
        "next_steps": (
            f"Дальнейшие вызовы делайте с dataset_id='{new_record.dataset_id}'. "
            f"Список действий стоит упомянуть в разделе «Ограничения» отчёта."
        ),
    }
