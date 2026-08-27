"""Доменные исключения.

Каждое сообщение написано так, чтобы LLM могла по нему *починить* вызов
самостоятельно: в тексте всегда есть подсказка, что именно сделать дальше.
Это одна из ключевых рекомендаций гайдлайнов по проектированию MCP-серверов.
"""

from __future__ import annotations


class AnalyticsError(Exception):
    """Базовое исключение сервера. Ловится на уровне транспорта."""

    #: HTTP-код, который вернёт REST-транспорт.
    status_code: int = 400


class DatasetNotFoundError(AnalyticsError):
    """Запрошен несуществующий dataset_id."""

    status_code = 404

    def __init__(self, dataset_id: str, available: list[str] | None = None) -> None:
        hint = (
            f" Доступные идентификаторы: {', '.join(available)}."
            if available
            else " Сначала вызовите load_data, чтобы получить dataset_id."
        )
        super().__init__(f"Датасет '{dataset_id}' не найден.{hint}")


class ColumnNotFoundError(AnalyticsError):
    """Указана колонка, которой нет в датафрейме."""

    def __init__(self, column: str, available: list[str]) -> None:
        preview = ", ".join(available[:25])
        super().__init__(
            f"Колонка '{column}' отсутствует. Доступные колонки: {preview}. "
            f"Вызовите describe_data, чтобы увидеть полную структуру."
        )


class UnsupportedFormatError(AnalyticsError):
    """Формат файла не поддерживается загрузчиком."""

    def __init__(self, suffix: str, supported: list[str]) -> None:
        super().__init__(
            f"Формат '{suffix}' не поддерживается. Доступно: {', '.join(supported)}."
        )


class DataLoadError(AnalyticsError):
    """Не удалось прочитать источник данных."""


class InvalidArgumentError(AnalyticsError):
    """Аргумент синтаксически корректен, но бессмыслен для этих данных."""
