"""Реестр инструментов — ядро расширяемости системы.

Идея: инструмент описывается ровно один раз — обычной Python-функцией
с типизированной сигнатурой и докстрингом. Реестр хранит её вместе с
метаданными, а транспорты (MCP и REST) сами обходят реестр и публикуют
инструменты в своём формате.

Следствие: чтобы добавить новый инструмент, достаточно положить функцию
с декоратором ``@tool`` в пакет ``analytics_mcp.tools``. Ни ядро, ни
транспорты при этом не меняются.

Пример::

    from analytics_mcp.core.registry import tool

    @tool(tags=("stats",))
    def count_rows(dataset_id: str) -> dict:
        '''Возвращает число строк в датасете.'''
        ...
"""

from __future__ import annotations

import inspect
from dataclasses import dataclass
from typing import Any, Callable, Iterator

from pydantic import BaseModel, create_model

ToolFn = Callable[..., Any]


@dataclass(frozen=True)
class ToolSpec:
    """Полное описание одного инструмента."""

    name: str
    description: str
    fn: ToolFn
    #: Теги для группировки в документации и фильтрации.
    tags: tuple[str, ...] = ()
    #: MCP-аннотации поведения (подсказки клиенту).
    read_only: bool = True
    destructive: bool = False
    idempotent: bool = True
    #: Человекочитаемый заголовок для UI клиента.
    title: str | None = None
    #: Имя скилла, который реализует логику (для документации архитектуры).
    skill: str | None = None

    def args_model(self) -> type[BaseModel]:
        """Строит Pydantic-модель аргументов из сигнатуры функции.

        Используется REST-транспортом, чтобы FastAPI сгенерировал корректную
        OpenAPI-схему. MCP-транспорт выводит схему самостоятельно из той же
        сигнатуры, поэтому источник истины остаётся один.
        """
        return build_args_model(self.fn, model_name=f"{_camel(self.name)}Args")

    def mcp_annotations(self) -> dict[str, Any]:
        """Аннотации в формате MCP ToolAnnotations."""
        return {
            "title": self.title or _humanize(self.name),
            "readOnlyHint": self.read_only,
            "destructiveHint": self.destructive,
            "idempotentHint": self.idempotent,
            "openWorldHint": False,
        }


class ToolRegistry:
    """Хранилище инструментов с защитой от дублей имён."""

    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> ToolSpec:
        """Добавляет инструмент в реестр."""
        if spec.name in self._tools:
            raise ValueError(
                f"Инструмент '{spec.name}' уже зарегистрирован. "
                f"Имена должны быть уникальны в пределах сервера."
            )
        self._tools[spec.name] = spec
        return spec

    def tool(
        self,
        name: str | None = None,
        *,
        description: str | None = None,
        tags: tuple[str, ...] = (),
        read_only: bool = True,
        destructive: bool = False,
        idempotent: bool = True,
        title: str | None = None,
        skill: str | None = None,
    ) -> Callable[[ToolFn], ToolFn]:
        """Декоратор регистрации. Возвращает функцию нетронутой.

        Функция не оборачивается, поэтому её по-прежнему можно вызывать
        напрямую из тестов и из других инструментов.
        """

        def decorator(fn: ToolFn) -> ToolFn:
            doc = inspect.getdoc(fn) or ""
            self.register(
                ToolSpec(
                    name=name or fn.__name__,
                    description=description or doc,
                    fn=fn,
                    tags=tags,
                    read_only=read_only,
                    destructive=destructive,
                    idempotent=idempotent,
                    title=title,
                    skill=skill,
                )
            )
            return fn

        return decorator

    def get(self, name: str) -> ToolSpec:
        """Возвращает инструмент по имени."""
        if name not in self._tools:
            raise KeyError(
                f"Инструмент '{name}' не найден. "
                f"Зарегистрированы: {', '.join(sorted(self._tools))}"
            )
        return self._tools[name]

    def all(self) -> list[ToolSpec]:
        """Все инструменты в порядке регистрации."""
        return list(self._tools.values())

    def __iter__(self) -> Iterator[ToolSpec]:
        return iter(self._tools.values())

    def __len__(self) -> int:
        return len(self._tools)


def build_args_model(fn: ToolFn, model_name: str = "Args") -> type[BaseModel]:
    """Собирает Pydantic-модель из сигнатуры функции.

    ``eval_str=True`` обязателен: модули инструментов объявляют
    ``from __future__ import annotations``, поэтому без вычисления аннотаций
    в поля модели попали бы строки вроде ``"Literal['flag', 'clip']"``.
    Pydantic не смог бы их разрешить, и FastAPI отдавал бы 500 при генерации
    ``/openapi.json``.
    """
    signature = inspect.signature(fn, eval_str=True)
    fields: dict[str, tuple[Any, Any]] = {}

    for param_name, param in signature.parameters.items():
        if param.kind in (param.VAR_POSITIONAL, param.VAR_KEYWORD):
            continue
        annotation = Any if param.annotation is inspect.Parameter.empty else param.annotation
        default = ... if param.default is inspect.Parameter.empty else param.default
        fields[param_name] = (annotation, default)

    return create_model(model_name, **fields)  # type: ignore[call-overload]


def _camel(snake: str) -> str:
    return "".join(part.capitalize() for part in snake.split("_"))


def _humanize(snake: str) -> str:
    return snake.replace("_", " ").capitalize()


#: Глобальный реестр процесса. Транспорты читают именно его.
registry = ToolRegistry()

#: Короткий алиас для декоратора — то, что импортируют модули в tools/.
tool = registry.tool
