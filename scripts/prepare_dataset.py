#!/usr/bin/env python3
"""Подготовка тестовых данных из Kaggle Superstore.

Делает две вещи:

1. приводит исходный датасет к колонкам, заявленным в ТЗ
   (Date, Product, Region, Sales, Quantity, Profit) плюс несколько
   дополнительных разрезов, полезных для анализа;
2. порождает «грязную» копию с воспроизводимыми дефектами.

Второй шаг нужен потому, что Superstore практически идеально чист:
без пропусков и дубликатов скилл очистки нечего продемонстрировать.
Дефекты вносятся детерминированно (фиксированный seed) и подробно
документируются в README — это тестовый стенд, а не подделка данных.

Использование::

    python scripts/prepare_dataset.py --input ~/Downloads/Sample-Superstore.csv
    python scripts/prepare_dataset.py --synthetic   # без Kaggle, для проверки
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTDIR = REPO_ROOT / "data"
SEED = 42

#: Как называются нужные колонки в разных выгрузках Superstore.
COLUMN_ALIASES: dict[str, tuple[str, ...]] = {
    "Date": ("Order Date", "OrderDate", "Date"),
    "Product": ("Product Name", "ProductName", "Product", "Sub-Category"),
    "Region": ("Region",),
    "Sales": ("Sales",),
    "Quantity": ("Quantity", "Qty"),
    "Profit": ("Profit",),
    "Category": ("Category",),
    "Sub-Category": ("Sub-Category", "SubCategory"),
    "Segment": ("Segment",),
    "Discount": ("Discount",),
    "State": ("State",),
    "Ship Mode": ("Ship Mode", "ShipMode"),
}

REQUIRED = ("Date", "Product", "Region", "Sales", "Quantity", "Profit")


def normalize(df: pd.DataFrame) -> pd.DataFrame:
    """Приводит выгрузку Superstore к целевому набору колонок."""
    df.columns = [str(c).strip() for c in df.columns]
    lookup = {c.lower(): c for c in df.columns}

    result = pd.DataFrame()
    for target, aliases in COLUMN_ALIASES.items():
        for alias in aliases:
            if alias.lower() in lookup:
                result[target] = df[lookup[alias.lower()]]
                break

    missing = [c for c in REQUIRED if c not in result.columns]
    if missing:
        raise SystemExit(
            f"В исходном файле не найдены обязательные колонки: {', '.join(missing)}.\n"
            f"Доступные колонки: {', '.join(df.columns)}"
        )

    result["Date"] = pd.to_datetime(result["Date"], errors="coerce", format="mixed")
    result = result.dropna(subset=["Date"]).sort_values("Date").reset_index(drop=True)

    for column in ("Sales", "Quantity", "Profit", "Discount"):
        if column in result.columns:
            result[column] = pd.to_numeric(result[column], errors="coerce")

    return result


def make_synthetic(rows: int = 4000) -> pd.DataFrame:
    """Генерирует датасет формы Superstore — фолбэк без доступа к Kaggle.

    В данные закладывается восходящий тренд, годовая сезонность и связка
    «высокая скидка -> отрицательная прибыль», чтобы выводы анализа были
    содержательными, а не случайным шумом.
    """
    rng = np.random.default_rng(SEED)

    categories = {
        "Furniture": ["Bookcases", "Chairs", "Tables", "Furnishings"],
        "Office Supplies": ["Binders", "Paper", "Storage", "Art", "Appliances"],
        "Technology": ["Phones", "Machines", "Accessories", "Copiers"],
    }
    regions = ["West", "East", "Central", "South"]
    segments = ["Consumer", "Corporate", "Home Office"]
    ship_modes = ["Standard Class", "Second Class", "First Class", "Same Day"]

    dates = pd.to_datetime("2021-01-01") + pd.to_timedelta(
        rng.integers(0, 365 * 4, rows), unit="D"
    )

    records = []
    for date in dates:
        category = rng.choice(list(categories), p=[0.32, 0.42, 0.26])
        sub_category = rng.choice(categories[category])
        region = rng.choice(regions, p=[0.32, 0.28, 0.22, 0.18])

        # Тренд + годовая сезонность с пиком в ноябре-декабре.
        years_passed = (date - pd.Timestamp("2021-01-01")).days / 365.25
        trend = 1 + 0.16 * years_passed
        seasonal = 1 + 0.34 * np.sin((date.month - 3) / 12 * 2 * np.pi)

        base = {"Furniture": 340, "Office Supplies": 110, "Technology": 520}[category]
        sales = float(rng.lognormal(np.log(base * trend * seasonal), 0.85))
        quantity = int(rng.integers(1, 12))
        discount = float(rng.choice([0, 0, 0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.7],
                                    p=[0.34, 0.14, 0.11, 0.12, 0.11, 0.08, 0.05, 0.03, 0.02]))

        # Ключевая закономерность: скидка выше ~30% съедает маржу.
        margin = 0.29 - discount * 1.15 + float(rng.normal(0, 0.06))
        records.append({
            "Date": date,
            "Product": f"{sub_category} {rng.integers(100, 999)}",
            "Region": region,
            "Sales": round(sales, 2),
            "Quantity": quantity,
            "Profit": round(sales * margin, 2),
            "Category": category,
            "Sub-Category": sub_category,
            "Segment": rng.choice(segments, p=[0.52, 0.30, 0.18]),
            "Discount": discount,
            "Ship Mode": rng.choice(ship_modes, p=[0.6, 0.19, 0.15, 0.06]),
        })

    return pd.DataFrame(records).sort_values("Date").reset_index(drop=True)


def inject_defects(df: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    """Вносит воспроизводимые дефекты для демонстрации очистки."""
    rng = np.random.default_rng(SEED)
    dirty = df.copy()
    log: list[str] = []

    # 1. Пропуски в метриках (~4%).
    for column, share in (("Sales", 0.035), ("Profit", 0.045), ("Quantity", 0.02)):
        if column not in dirty.columns:
            continue
        count = int(len(dirty) * share)
        idx = rng.choice(dirty.index, size=count, replace=False)
        dirty.loc[idx, column] = np.nan
        log.append(f"{column}: {count} пропусков")

    # 2. Полные дубликаты строк.
    dup_count = max(25, int(len(dirty) * 0.008))
    duplicates = dirty.sample(dup_count, random_state=SEED)
    dirty = pd.concat([dirty, duplicates], ignore_index=True)
    log.append(f"полных дубликатов строк: {dup_count}")

    # 3. Разнобой в написании регионов.
    if "Region" in dirty.columns:
        idx = rng.choice(dirty.index, size=int(len(dirty) * 0.06), replace=False)
        variants = {"West": "west", "East": " East ", "Central": "CENTRAL", "South": "south "}
        dirty.loc[idx, "Region"] = dirty.loc[idx, "Region"].map(
            lambda v: variants.get(v, v)
        )
        log.append(f"неоднородное написание Region: {len(idx)} строк")

    # 4. Экстремальные выбросы в Sales.
    if "Sales" in dirty.columns:
        idx = rng.choice(dirty.index, size=12, replace=False)
        dirty.loc[idx, "Sales"] = dirty.loc[idx, "Sales"].fillna(1000) * rng.uniform(
            18, 45, size=len(idx)
        )
        log.append(f"экстремальных выбросов Sales: {len(idx)}")

    # 5. Смешанные форматы даты — заодно проверяем парсер загрузчика.
    dirty["Date"] = pd.to_datetime(dirty["Date"])
    mixed_idx = rng.choice(dirty.index, size=int(len(dirty) * 0.1), replace=False)
    dirty["Date"] = dirty["Date"].dt.strftime("%Y-%m-%d")
    dirty.loc[mixed_idx, "Date"] = pd.to_datetime(
        dirty.loc[mixed_idx, "Date"]
    ).dt.strftime("%d/%m/%Y")
    log.append(f"альтернативный формат даты: {len(mixed_idx)} строк")

    return dirty.sample(frac=1, random_state=SEED).reset_index(drop=True), log


def main() -> int:
    """Точка входа CLI."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, help="Путь к Sample-Superstore.csv с Kaggle")
    parser.add_argument("--synthetic", action="store_true",
                        help="Сгенерировать данные вместо загрузки Kaggle-файла")
    parser.add_argument("--outdir", type=Path, default=DEFAULT_OUTDIR)
    parser.add_argument("--rows", type=int, default=4000,
                        help="Число строк для синтетического режима")
    args = parser.parse_args()

    if not args.input and not args.synthetic:
        parser.error("Укажите --input <файл с Kaggle> либо --synthetic")

    if args.synthetic:
        print(f"Генерация синтетических данных ({args.rows} строк)…")
        clean = make_synthetic(args.rows)
    else:
        print(f"Чтение {args.input}…")
        raw = pd.read_csv(args.input, encoding_errors="replace")
        clean = normalize(raw)

    args.outdir.mkdir(parents=True, exist_ok=True)
    clean_path = args.outdir / "superstore_clean.csv"
    clean.to_csv(clean_path, index=False)
    print(f"  → {clean_path.name}: {len(clean):,} строк, {clean.shape[1]} колонок")

    dirty, log = inject_defects(clean)
    dirty_path = args.outdir / "superstore_raw.csv"
    dirty.to_csv(dirty_path, index=False)
    print(f"  → {dirty_path.name}: {len(dirty):,} строк")
    print("\nВнесённые дефекты (детерминированно, seed=42):")
    for line in log:
        print(f"  · {line}")

    period = pd.to_datetime(clean['Date'])
    print(f"\nПериод данных: {period.min():%Y-%m-%d} — {period.max():%Y-%m-%d}")
    print("Готово. Проверьте: python -m analytics_mcp.selfcheck")
    return 0


if __name__ == "__main__":
    sys.exit(main())
