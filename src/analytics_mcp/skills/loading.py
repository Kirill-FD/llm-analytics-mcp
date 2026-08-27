"""DataLoadingSkill — загрузка данных и определение их структуры.

Поддерживает три вида источника, что критично для работы через веб-чат:
загруженный в браузер файл лежит на серверах платформы и локальному
серверу недоступен, поэтому нужен путь через каталог или URL.

* короткое имя из каталога ``data/`` — ``"superstore_raw"``;
* локальный путь — ``"./data/my.csv"``;
* HTTP(S)-ссылка — ``"https://raw.githubusercontent.com/.../sales.csv"``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import numpy as np
import pandas as pd

from analytics_mcp.config import DATA_DIR, SAMPLE_ROWS
from analytics_mcp.core.errors import DataLoadError, UnsupportedFormatError
from analytics_mcp.core.models import ColumnProfile, DatasetProfile
from analytics_mcp.skills.base import Skill, skill_registry

#: Расширение -> функция чтения pandas.
READERS: dict[str, str] = {
    ".csv": "read_csv",
    ".tsv": "read_csv",
    ".txt": "read_csv",
    ".xlsx": "read_excel",
    ".xls": "read_excel",
    ".json": "read_json",
    ".parquet": "read_parquet",
}

#: Доля непустых значений, при которой строковая колонка признаётся датой.
_DATE_PARSE_THRESHOLD = 0.8

#: Суффикс служебных колонок, создаваемых DataCleaningSkill.
OUTLIER_FLAG_SUFFIX = "_is_outlier"


def is_text_dtype(series: pd.Series) -> bool:
    """Проверяет, что колонка текстовая.

    Нужна отдельная функция, потому что pandas 2.x хранит строки как
    ``object``, а pandas 3.x по умолчанию использует ``StringDtype``.
    Прямое сравнение ``dtype == object`` на третьей ветке молча возвращает
    False и выключает всю обработку строковых колонок.
    """
    return pd.api.types.is_string_dtype(series) or series.dtype == object


class DataLoadingSkill(Skill):
    """Читает источник данных и строит его профиль."""

    name = "DataLoadingSkill"
    description = (
        "Загружает CSV/TSV/Excel/JSON/Parquet из каталога, локального пути "
        "или по HTTP(S)-ссылке; определяет типы колонок, пропуски и дубликаты."
    )

    def run(self, source: str) -> tuple[pd.DataFrame, str]:
        """Загружает данные.

        Args:
            source: Имя из каталога, путь к файлу или URL.

        Returns:
            Кортеж ``(DataFrame, нормализованное описание источника)``.
        """
        resolved, suffix = self._resolve(source)
        reader_name = READERS.get(suffix)
        if reader_name is None:
            raise UnsupportedFormatError(suffix, sorted(READERS))

        kwargs: dict[str, Any] = {}
        if suffix == ".tsv":
            kwargs["sep"] = "\t"
        if reader_name == "read_csv":
            # Superstore и многие выгрузки из Excel идут в latin-1.
            kwargs.setdefault("encoding_errors", "replace")

        try:
            df = getattr(pd, reader_name)(resolved, **kwargs)
        except Exception as exc:  # noqa: BLE001 — оборачиваем любую ошибку чтения
            raise DataLoadError(
                f"Не удалось прочитать источник '{source}': {exc}. "
                f"Проверьте формат файла и доступность пути. "
                f"Список готовых датасетов доступен через list_datasets."
            ) from exc

        if df.empty:
            raise DataLoadError(f"Источник '{source}' прочитан, но не содержит строк.")

        df = self._post_process(df)
        return df, str(resolved)

    # ------------------------------------------------------------------
    # Разрешение источника
    # ------------------------------------------------------------------

    @staticmethod
    def _resolve(source: str) -> tuple[str, str]:
        """Приводит источник к паре ``(путь_или_url, расширение)``."""
        parsed = urlparse(source)
        if parsed.scheme in ("http", "https"):
            suffix = Path(parsed.path).suffix.lower() or ".csv"
            return source, suffix

        path = Path(source).expanduser()
        if path.exists():
            return str(path), path.suffix.lower()

        # Короткое имя из каталога данных: "superstore_raw" -> data/superstore_raw.csv
        if not path.suffix:
            for candidate_suffix in READERS:
                candidate = DATA_DIR / f"{source}{candidate_suffix}"
                if candidate.exists():
                    return str(candidate), candidate_suffix
        else:
            candidate = DATA_DIR / source
            if candidate.exists():
                return str(candidate), candidate.suffix.lower()

        available = sorted(p.stem for p in DATA_DIR.glob("*") if p.suffix in READERS)
        raise DataLoadError(
            f"Источник '{source}' не найден. "
            f"Доступные датасеты в каталоге: {', '.join(available) or 'нет'}. "
            f"Также можно передать локальный путь или HTTP(S)-ссылку."
        )

    @staticmethod
    def _post_process(df: pd.DataFrame) -> pd.DataFrame:
        """Нормализует имена колонок и распознаёт даты."""
        df = df.copy()
        df.columns = [str(c).strip() for c in df.columns]

        for column in df.columns:
            if not is_text_dtype(df[column]):
                continue
            lowered = column.lower()
            if not any(token in lowered for token in ("date", "time", "дата", "день")):
                continue
            parsed = pd.to_datetime(df[column], errors="coerce", format="mixed")
            non_null = df[column].notna().sum()
            if non_null and parsed.notna().sum() / non_null >= _DATE_PARSE_THRESHOLD:
                df[column] = parsed

        return df

    # ------------------------------------------------------------------
    # Профилирование
    # ------------------------------------------------------------------

    def profile(self, df: pd.DataFrame, dataset_id: str, source: str) -> DatasetProfile:
        """Строит компактный профиль датасета.

        Ответ намеренно сжат: полный ``df.describe()`` по широкой таблице
        забивает контекстное окно модели и ухудшает качество рассуждений.
        """
        profiles = [self._profile_column(df[column]) for column in df.columns]
        warnings: list[str] = []

        duplicated = int(df.duplicated().sum())
        if duplicated:
            warnings.append(f"Найдено {duplicated} полных дубликатов строк.")

        heavy_missing = [p.name for p in profiles if p.missing_pct > 20]
        if heavy_missing:
            warnings.append(
                f"Более 20% пропусков в колонках: {', '.join(heavy_missing)}."
            )

        constant = [p.name for p in profiles if p.unique <= 1]
        if constant:
            warnings.append(f"Константные колонки (бесполезны для анализа): {', '.join(constant)}.")

        sample = (
            df.head(SAMPLE_ROWS)
            .replace({np.nan: None})
            .astype(object)
            .where(pd.notna(df.head(SAMPLE_ROWS)), None)
            .to_dict(orient="records")
        )

        return DatasetProfile(
            dataset_id=dataset_id,
            source=source,
            rows=int(len(df)),
            columns=int(df.shape[1]),
            memory_mb=round(df.memory_usage(deep=True).sum() / 1024**2, 2),
            duplicated_rows=duplicated,
            columns_profile=profiles,
            sample=_jsonable(sample),
            warnings=warnings,
        )

    @staticmethod
    def _profile_column(series: pd.Series) -> ColumnProfile:
        """Профиль одной колонки с семантическим типом."""
        total = len(series)
        missing = int(series.isna().sum())
        semantic = classify_column(series)

        stats: dict[str, Any] = {}
        if semantic == "numeric":
            described = series.describe()
            stats = {
                "min": _num(described.get("min")),
                "max": _num(described.get("max")),
                "mean": _num(described.get("mean")),
                "median": _num(series.median()),
                "std": _num(described.get("std")),
                "negatives": int((series < 0).sum()),
            }
        elif semantic == "datetime":
            valid = series.dropna()
            if not valid.empty:
                stats = {
                    "min": str(valid.min().date()),
                    "max": str(valid.max().date()),
                    "span_days": int((valid.max() - valid.min()).days),
                }
        else:
            counts = series.astype("string").value_counts().head(5)
            stats = {"top_values": {str(k): int(v) for k, v in counts.items()}}

        sample_values = [
            _scalar(v) for v in series.dropna().unique()[:3]
        ]

        return ColumnProfile(
            name=str(series.name),
            dtype=str(series.dtype),
            semantic_type=semantic,
            missing=missing,
            missing_pct=round(missing / total * 100, 2) if total else 0.0,
            unique=int(series.nunique(dropna=True)),
            sample_values=sample_values,
            stats=stats,
        )


def classify_column(series: pd.Series) -> str:
    """Определяет семантический тип колонки.

    Именно на этой функции держится автоподбор графиков: тип определяет,
    какая визуализация имеет смысл.
    """
    if pd.api.types.is_datetime64_any_dtype(series):
        return "datetime"
    if pd.api.types.is_bool_dtype(series):
        return "boolean"
    if pd.api.types.is_numeric_dtype(series):
        # Числовой идентификатор с высокой кардинальностью — не метрика.
        name = str(series.name).lower()
        if any(token in name for token in ("id", "код", "zip", "postal")):
            return "categorical"
        return "numeric"

    non_null = series.dropna()
    if non_null.empty:
        return "text"
    ratio = non_null.nunique() / len(non_null)
    # Много уникальных значений при длинных строках — свободный текст.
    if ratio > 0.6 and non_null.astype(str).str.len().mean() > 25:
        return "text"
    return "categorical"


def _num(value: Any) -> float | None:
    """Безопасно приводит значение к float для JSON."""
    if value is None or pd.isna(value):
        return None
    return round(float(value), 4)


def _scalar(value: Any) -> Any:
    """Приводит значение pandas/numpy к JSON-совместимому скаляру."""
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating,)):
        return round(float(value), 4)
    if isinstance(value, (pd.Timestamp,)):
        return str(value.date())
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    return str(value)


def _jsonable(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Рекурсивно приводит записи к JSON-совместимому виду."""
    return [{k: _scalar(v) for k, v in record.items()} for record in records]


#: Экземпляр скилла, используемый инструментами.
loading_skill = skill_registry.register(DataLoadingSkill())
