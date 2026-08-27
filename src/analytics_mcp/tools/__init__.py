"""Пакет инструментов.

Автоимпорт всех модулей пакета — механизм плагинной архитектуры.
Чтобы добавить инструмент в систему, достаточно положить сюда новый
модуль с функциями, помеченными декоратором ``@tool``: он подхватится
при старте автоматически, без правок ядра и транспортов.
"""

from __future__ import annotations

import importlib
import pkgutil


def load_all() -> list[str]:
    """Импортирует все модули пакета, регистрируя их инструменты.

    Returns:
        Имена загруженных модулей.
    """
    loaded: list[str] = []
    for module_info in pkgutil.iter_modules(__path__):
        if module_info.name.startswith("_"):
            continue
        importlib.import_module(f"{__name__}.{module_info.name}")
        loaded.append(module_info.name)
    return loaded
