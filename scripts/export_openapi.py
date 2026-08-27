#!/usr/bin/env python3
"""Выгрузка OpenAPI-спецификации в файл.

Спецификация нужна для настройки ChatGPT Custom GPT Action: её содержимое
вставляется в поле Schema конструктора Action.

Запуск::

    PUBLIC_BASE_URL=https://ваш-домен.ngrok-free.app python scripts/export_openapi.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from analytics_mcp.app import create_app  # noqa: E402
from analytics_mcp.config import PUBLIC_BASE_URL  # noqa: E402


def main() -> int:
    """Генерирует openapi.json в корне репозитория."""
    spec = create_app().openapi()
    output = Path(__file__).resolve().parents[1] / "openapi.json"
    output.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")

    operations = [
        details["operationId"]
        for path, methods in spec["paths"].items()
        for details in methods.values()
        if path.startswith("/tools/")
    ]
    print(f"Записано: {output}")
    print(f"Адрес сервера в спецификации: {PUBLIC_BASE_URL}")
    print(f"Операций: {len(operations)} — {', '.join(sorted(operations))}")
    if PUBLIC_BASE_URL.startswith("http://127.0.0.1"):
        print("\nВНИМАНИЕ: указан localhost. Для Custom GPT Action переменная "
              "PUBLIC_BASE_URL должна содержать публичный HTTPS-адрес.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
