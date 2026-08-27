"""Централизованная конфигурация сервера.

Все пути и внешние настройки собраны здесь, чтобы ни один модуль
бизнес-логики не занимался разрешением путей самостоятельно.
"""

from __future__ import annotations

import os
from pathlib import Path

# Корень репозитория: .../src/analytics_mcp/config.py -> вверх на три уровня
BASE_DIR: Path = Path(__file__).resolve().parents[2]

# Читаем .env до первого обращения к os.getenv, иначе все настройки
# молча возьмутся из значений по умолчанию.
try:
    from dotenv import load_dotenv

    load_dotenv(BASE_DIR / ".env")
except ImportError:  # пакет не установлен — работаем на переменных окружения
    pass

#: Каталог с датасетами, которые сервер показывает через ``list_datasets``.
DATA_DIR: Path = Path(os.getenv("DATA_DIR") or BASE_DIR / "data").resolve()

#: Каталог для всего, что порождается во время работы (не коммитится).
RUNTIME_DIR: Path = Path(os.getenv("RUNTIME_DIR") or BASE_DIR / "runtime").resolve()
PLOTS_DIR: Path = RUNTIME_DIR / "plots"
REPORTS_DIR: Path = RUNTIME_DIR / "reports"

#: Публичный адрес сервера. Нужен, чтобы отдавать наружу ссылки на PNG.
PUBLIC_BASE_URL: str = (os.getenv("PUBLIC_BASE_URL") or "http://127.0.0.1:8000").rstrip("/")

#: Префикс, по которому раздаются сгенерированные артефакты.
STATIC_URL_PREFIX: str = "/static"

#: Host-заголовки, которым доверяет MCP-транспорт (защита от DNS rebinding).
MCP_ALLOWED_HOSTS: list[str] = [
    h.strip()
    for h in (
        os.getenv("MCP_ALLOWED_HOSTS")
        or "127.0.0.1:*,localhost:*,*.ngrok-free.app,*.ngrok.app"
    ).split(",")
    if h.strip()
]

#: Максимальное число датасетов в памяти (защита от разрастания процесса).
MAX_DATASETS: int = int(os.getenv("MAX_DATASETS", "32"))

#: Сколько строк-примеров отдавать LLM в профиле датасета.
SAMPLE_ROWS: int = int(os.getenv("SAMPLE_ROWS", "5"))

SERVER_NAME = "analytics_mcp"
SERVER_VERSION = "1.0.0"


def ensure_runtime_dirs() -> None:
    """Создаёт рабочие каталоги, если их ещё нет."""
    for path in (RUNTIME_DIR, PLOTS_DIR, REPORTS_DIR):
        path.mkdir(parents=True, exist_ok=True)


def public_url(relative_path: str) -> str:
    """Собирает абсолютный URL артефакта из его относительного пути."""
    return f"{PUBLIC_BASE_URL}{STATIC_URL_PREFIX}/{relative_path.lstrip('/')}"
