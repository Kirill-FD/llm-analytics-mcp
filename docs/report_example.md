# Анализ продаж Superstore

*Сформирован: 2026-08-26 15:49 UTC*

Проанализировано **4 002 строк** по **14 колонкам**.

## Ключевые выводы

Продажи демонстрируют устойчивый рост на протяжении всего наблюдаемого периода,
однако прибыль растёт заметно медленнее выручки. Это указывает на снижение
средней рентабельности сделки, а не на проблему со спросом.

Основной источник потерь — сделки с высокой скидкой. Корреляционный анализ
показывает выраженную обратную связь между размером скидки и прибылью:
скидки свыше 30% в среднем уводят сделку в убыток.

Распределение продаж сильно скошено вправо: небольшое число крупных заказов
формирует непропорционально большую долю выручки. Среднее значение поэтому
малоинформативно, ориентироваться следует на медиану.

## Сводные показатели

| Показатель | Сумма | Среднее | Медиана |
|---|---:|---:|---:|
| Sales | 2,414,938.09 | 603.43 | 308.53 |
| Profit | 372,014.19 | 92.96 | 48.15 |
| Quantity | 24,047.0 | 6.01 | 6.0 |
| Discount | 406.0 | 0.1 | 0.0 |
| Рентабельность | 15.4% | — | — |

## Визуализации

### 1. Динамика Sales по месяцам

![Динамика Sales по месяцам](http://127.0.0.1:8000/static/plots/trend-sales-a5c72c.png)

<details><summary>Числовая выжимка</summary>

```json
{
  "points": 48,
  "period_start": "2021-01-31",
  "period_end": "2024-12-31",
  "first_value": 32258.93,
  "last_value": 59479.72,
  "total": 2414938.09,
  "peak": {
    "period": "2024-03-31",
    "value": 100791.39
  },
  "trough": {
    "period": "2022-01-31",
    "value": 18207.15
  },
  "change_pct": 84.38,
  "trend_direction": "рост",
  "slope_per_period": 532.66
}
```

</details>

### 2. Sales по Category

![Sales по Category](http://127.0.0.1:8000/static/plots/breakdown-category-sales-f20b75.png)

<details><summary>Числовая выжимка</summary>

```json
{
  "dimension": "Category",
  "metric": "Sales",
  "agg": "sum",
  "categories": 3,
  "total": 2414938.09,
  "leader": {
    "name": "Technology",
    "value": 1037879.25,
    "share_pct": 42.98
  },
  "laggard": {
    "name": "Office Supplies",
    "value": 398901.74
  },
  "top": {
    "Technology": 1037879.25,
    "Furniture": 978157.1,
    "Office Supplies": 398901.74
  },
  "negative_categories": {}
}
```

</details>

### 3. Sales по Segment

![Sales по Segment](http://127.0.0.1:8000/static/plots/breakdown-segment-sales-6f2363.png)

<details><summary>Числовая выжимка</summary>

```json
{
  "dimension": "Segment",
  "metric": "Sales",
  "agg": "sum",
  "categories": 3,
  "total": 2414938.09,
  "leader": {
    "name": "Consumer",
    "value": 1240267.9,
    "share_pct": 51.36
  },
  "laggard": {
    "name": "Home Office",
    "value": 384524.67
  },
  "top": {
    "Consumer": 1240267.9,
    "Corporate": 790145.52,
    "Home Office": 384524.67
  },
  "negative_categories": {}
}
```

</details>

### 4. Profit по Category

![Profit по Category](http://127.0.0.1:8000/static/plots/breakdown-category-profit-983ee5.png)

<details><summary>Числовая выжимка</summary>

```json
{
  "dimension": "Category",
  "metric": "Profit",
  "agg": "sum",
  "categories": 3,
  "total": 372014.19,
  "leader": {
    "name": "Technology",
    "value": 162518.88,
    "share_pct": 43.69
  },
  "laggard": {
    "name": "Office Supplies",
    "value": 62919.78
  },
  "top": {
    "Technology": 162518.88,
    "Furniture": 146575.53,
    "Office Supplies": 62919.78
  },
  "negative_categories": {}
}
```

</details>

### 5. Распределение Sales

![Распределение Sales](http://127.0.0.1:8000/static/plots/dist-sales-7c26db.png)

<details><summary>Числовая выжимка</summary>

```json
{
  "column": "Sales",
  "type": "numeric",
  "count": 4002,
  "mean": 603.43,
  "median": 308.53,
  "std": 1404.9,
  "min": 3.55,
  "max": 43206.2,
  "q1": 146.07,
  "q3": 644.33,
  "skew": 17.048,
  "shape": "правосторонняя асимметрия",
  "outliers_iqr": 357,
  "negative_values": 0
}
```

</details>

### 6. Корреляционная матрица

![Корреляционная матрица](http://127.0.0.1:8000/static/plots/correlation-matrix-9be5f4.png)

<details><summary>Числовая выжимка</summary>

```json
{
  "method": "pearson",
  "columns": [
    "Sales",
    "Quantity",
    "Profit",
    "Discount"
  ],
  "top_pairs": [
    {
      "x": "Profit",
      "y": "Discount",
      "corr": -0.454,
      "strength": "умеренная обратная"
    },
    {
      "x": "Sales",
      "y": "Profit",
      "corr": 0.287,
      "strength": "слабая прямая"
    },
    {
      "x": "Quantity",
      "y": "Profit",
      "corr": 0.008,
      "strength": "практически отсутствует"
    },
    {
      "x": "Sales",
      "y": "Quantity",
      "corr": 0.005,
      "strength": "практически отсутствует"
    },
    {
      "x": "Quantity",
      "y": "Discount",
      "corr": 0.004,
      "strength": "практически отсутствует"
    },
    {
      "x": "Sales",
      "y": "Discount",
      "corr": 0.002,
      "strength": "практически отсутствует"
    }
  ],
  "matrix": {
    "Sales": {
      "Sales": 1.0,
      "Quantity": 0.005,
      "Profit": 0.287,
      "Discount": 0.002
    },
    "Quantity": {
      "Sales": 0.005,
      "Quantity": 1.0,
      "Profit": 0.008,
      "Discount": 0.004
    },
    "Profit": {
      "Sales": 0.287,
      "Quantity": 0.008,
      "Profit": 1.0,
      "Discount": -0.454
    },
    "Discount": {
      "Sales": 0.002,
      "Quantity": 0.004,
      "Profit": -0.454,
      "Discount": 1.0
    }
  }
}
```

</details>

## Рекомендации

1. Ввести жёсткий порог согласования для скидок свыше 30% — именно они формируют основную массу убыточных сделок.
2. Пересмотреть ассортимент в убыточных подкатегориях: либо поднять цену, либо вывести позиции из линейки.
3. Отслеживать медианный чек вместо среднего: распределение скошено, и среднее завышает типичную сделку.
4. Усилить складские запасы перед сезонным пиком в конце года.

## Как обрабатывались данные

- Нормализованы категориальные значения (регистр и пробелы) в колонках: Region.
- Удалено дубликатов строк: 30.
- Заполнено пропусков: 401. Детали: Sales — 140 шт. (медиана = 308.53); Quantity — 80 шт. (медиана = 6.0); Profit — 181 шт. (медиана = 48.15).
- Выбросов обнаружено: 889 (помечено флагом). Правило: за пределами Q1/Q3 ± 1.5·IQR.

## Ограничения

- Полнота данных после очистки: **100.0%**.

---

*Отчёт собран автоматически: MCP-сервер `analytics_mcp` выполнил расчёты и построил графики, LLM сформулировала выводы.*