"""Базовая абстракция скилла.

Скилл — это законченный этап анализа (загрузка, очистка, визуализация,
генерация выводов, сборка отчёта). Скилл ничего не знает ни про MCP,
ни про HTTP, ни про формат ответа: он принимает данные и возвращает
типизированный результат.

Разделение «скилл ↔ инструмент» намеренное:

* один инструмент может задействовать несколько скиллов
  (``build_report`` вызывает Visualization + Insight + Reporting);
* один скилл может не иметь публичного инструмента вовсе;
* скиллы покрываются обычными юнит-тестами без поднятия сервера.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Iterator


class Skill(ABC):
    """Базовый класс для всех скиллов."""

    #: Короткое машинное имя, попадает в метаданные инструментов.
    name: str = "skill"
    #: Описание для документации и для ответа ``list_skills``.
    description: str = ""

    @abstractmethod
    def run(self, *args: Any, **kwargs: Any) -> Any:
        """Основная точка входа скилла."""

    def info(self) -> dict[str, str]:
        """Карточка скилла для интроспекции системы."""
        return {"name": self.name, "description": self.description}


class SkillRegistry:
    """Реестр скиллов — позволяет системе рассказать о себе."""

    def __init__(self) -> None:
        self._skills: dict[str, Skill] = {}

    def register(self, skill: Skill) -> Skill:
        """Регистрирует экземпляр скилла."""
        if skill.name in self._skills:
            raise ValueError(f"Скилл '{skill.name}' уже зарегистрирован.")
        self._skills[skill.name] = skill
        return skill

    def get(self, name: str) -> Skill:
        """Возвращает скилл по имени."""
        if name not in self._skills:
            raise KeyError(f"Скилл '{name}' не найден.")
        return self._skills[name]

    def all(self) -> list[Skill]:
        """Все зарегистрированные скиллы."""
        return list(self._skills.values())

    def __iter__(self) -> Iterator[Skill]:
        return iter(self._skills.values())

    def __len__(self) -> int:
        return len(self._skills)


#: Глобальный реестр скиллов.
skill_registry = SkillRegistry()
