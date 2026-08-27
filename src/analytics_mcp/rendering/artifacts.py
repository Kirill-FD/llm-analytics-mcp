"""Сохранение сгенерированных артефактов (графиков, отчётов).

Каждый график сохраняется на диск и одновременно кодируется в base64.
Первое нужно REST-транспорту и отчёту, второе — MCP-транспорту, который
показывает картинку прямо в чате.
"""

from __future__ import annotations

import base64
import io
import re
import uuid
from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.figure import Figure

from analytics_mcp.config import PLOTS_DIR, REPORTS_DIR, ensure_runtime_dirs, public_url

_SLUG_RE = re.compile(r"[^a-z0-9]+")


def slugify(value: str, max_length: int = 40) -> str:
    """Превращает произвольную строку в безопасное имя файла."""
    slug = _SLUG_RE.sub("-", value.lower()).strip("-")
    return (slug[:max_length] or "artifact").strip("-")


def save_figure(fig: Figure, name_hint: str) -> tuple[str, str, str]:
    """Сохраняет фигуру и закрывает её.

    Args:
        fig: Готовая фигура matplotlib.
        name_hint: Подсказка для имени файла (обычно заголовок графика).

    Returns:
        Кортеж ``(png_base64, public_url, local_path)``.
    """
    ensure_runtime_dirs()
    filename = f"{slugify(name_hint)}-{uuid.uuid4().hex[:6]}.png"
    path = PLOTS_DIR / filename

    buffer = io.BytesIO()
    fig.savefig(buffer, format="png", facecolor=fig.get_facecolor())
    fig.savefig(path, facecolor=fig.get_facecolor())
    plt.close(fig)

    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    return encoded, public_url(f"plots/{filename}"), str(path)


def save_report(content: str, name_hint: str, suffix: str) -> tuple[str, str]:
    """Сохраняет текстовый отчёт (Markdown или HTML).

    Returns:
        Кортеж ``(public_url, local_path)``.
    """
    ensure_runtime_dirs()
    filename = f"{slugify(name_hint)}-{uuid.uuid4().hex[:6]}{suffix}"
    path = REPORTS_DIR / filename
    path.write_text(content, encoding="utf-8")
    return public_url(f"reports/{filename}"), str(path)


def report_path(name_hint: str, suffix: str) -> Path:
    """Возвращает свободный путь для бинарного отчёта (например, PDF)."""
    ensure_runtime_dirs()
    return REPORTS_DIR / f"{slugify(name_hint)}-{uuid.uuid4().hex[:6]}{suffix}"
