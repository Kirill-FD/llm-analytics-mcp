"""Реестр датасетов, живущих в памяти процесса.

Зачем он нужен. В ТЗ инструменты описаны как ``describe_data(df)``, но
DataFrame нельзя передать через JSON-RPC: LLM физически не может положить
100 тысяч строк в аргумент вызова. Поэтому сервер stateful — он хранит
датафреймы у себя, а наружу отдаёт короткий ``dataset_id``. Все остальные
инструменты работают по этому идентификатору.

Побочная выгода: очистка данных не мутирует исходник, а порождает новую
версию датасета со ссылкой на родителя. Получается воспроизводимая цепочка
преобразований, которую LLM может описать в отчёте.
"""

from __future__ import annotations

import threading
import uuid
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

import pandas as pd

from analytics_mcp.config import MAX_DATASETS
from analytics_mcp.core.errors import ColumnNotFoundError, DatasetNotFoundError


@dataclass
class DatasetRecord:
    """Одна версия датасета вместе с историей происхождения."""

    dataset_id: str
    df: pd.DataFrame
    source: str
    created_at: datetime
    #: Человекочитаемое описание шага, породившего эту версию.
    note: str = ""
    #: dataset_id версии, из которой получена текущая.
    parent_id: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def summary(self) -> dict[str, Any]:
        """Компактная карточка для списков — без самих данных."""
        return {
            "dataset_id": self.dataset_id,
            "source": self.source,
            "rows": int(len(self.df)),
            "columns": int(self.df.shape[1]),
            "created_at": self.created_at.isoformat(timespec="seconds"),
            "note": self.note,
            "parent_id": self.parent_id,
        }

    def require_column(self, column: str) -> str:
        """Проверяет наличие колонки, поднимая понятную LLM ошибку."""
        if column not in self.df.columns:
            raise ColumnNotFoundError(column, list(self.df.columns))
        return column


class DatasetStore:
    """Потокобезопасное LRU-хранилище датасетов."""

    def __init__(self, max_items: int = MAX_DATASETS) -> None:
        self._items: OrderedDict[str, DatasetRecord] = OrderedDict()
        self._lock = threading.RLock()
        self._max_items = max_items
        self._last_id: str | None = None

    def put(
        self,
        df: pd.DataFrame,
        *,
        source: str,
        note: str = "",
        parent_id: str | None = None,
        extra: dict[str, Any] | None = None,
    ) -> DatasetRecord:
        """Кладёт датафрейм в хранилище и возвращает запись с новым id."""
        record = DatasetRecord(
            dataset_id=f"ds_{uuid.uuid4().hex[:8]}",
            df=df,
            source=source,
            created_at=datetime.now(timezone.utc),
            note=note,
            parent_id=parent_id,
            extra=extra or {},
        )
        with self._lock:
            self._items[record.dataset_id] = record
            self._items.move_to_end(record.dataset_id)
            self._last_id = record.dataset_id
            while len(self._items) > self._max_items:
                self._items.popitem(last=False)
        return record

    def get(self, dataset_id: str | None) -> DatasetRecord:
        """Возвращает датасет по id.

        Если ``dataset_id`` не передан, отдаётся последний использованный.
        Это заметно снижает количество ошибок у LLM в длинных диалогах:
        модель не обязана таскать идентификатор через каждый вызов.
        """
        with self._lock:
            key = dataset_id or self._last_id
            if key is None or key not in self._items:
                raise DatasetNotFoundError(
                    dataset_id or "<не указан>", list(self._items.keys())
                )
            self._items.move_to_end(key)
            self._last_id = key
            return self._items[key]

    def list(self) -> list[DatasetRecord]:
        """Все загруженные датасеты, свежие — первыми."""
        with self._lock:
            return list(reversed(self._items.values()))

    def clear(self) -> None:
        """Полная очистка. Используется в тестах."""
        with self._lock:
            self._items.clear()
            self._last_id = None


#: Единый экземпляр на процесс — им пользуются оба транспорта.
store = DatasetStore()
