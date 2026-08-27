"""MCP-транспорт — основной канал интеграции с Claude.

Адаптер обходит реестр инструментов и публикует каждый из них в MCP.
Функции инструментов при этом не меняются: вся специфика протокола
(в частности, возврат картинки прямо в диалог) живёт здесь.

Замечание по версиям SDK: начиная с ``mcp`` 2.x класс ``FastMCP``
переименован в ``MCPServer``. Импорт ниже поддерживает обе версии,
чтобы сервер не ломался при разных окружениях.
"""

from __future__ import annotations

import functools
import inspect
import json
from typing import Any

from mcp.types import ImageContent, TextContent

from analytics_mcp.config import (
    MCP_ALLOWED_HOSTS,
    SERVER_NAME,
    SERVER_VERSION,
)
from analytics_mcp.core.errors import AnalyticsError
from analytics_mcp.core.models import PlotResult
from analytics_mcp.core.registry import ToolSpec, registry

try:  # mcp >= 2.0
    from mcp.server.mcpserver import MCPServer as _Server
    from mcp.server.mcpserver.exceptions import ToolError
except ImportError:  # pragma: no cover — mcp 1.x
    from mcp.server.fastmcp import FastMCP as _Server  # type: ignore[assignment]
    from mcp.server.fastmcp.exceptions import ToolError  # type: ignore[no-redef]

INSTRUCTIONS = """\
Аналитический сервер для работы с табличными данными (CSV/Excel/JSON/Parquet).

Рекомендованный порядок работы:
1. list_datasets — узнать, какие данные доступны.
2. load_data — загрузить источник и получить dataset_id.
3. clean_data — при наличии предупреждений в профиле.
4. suggest_analysis — получить план анализа под структуру этих данных.
5. plot_trend / plot_breakdown / plot_distribution / correlation_analysis.
6. collect_evidence — получить проверяемые числа для выводов.
7. build_report — собрать итоговый документ.

Все количественные утверждения берите из полей summary и из collect_evidence,
а не из визуальной оценки графиков.
"""


def _to_content(result: Any) -> list[TextContent | ImageContent]:
    """Приводит результат инструмента к содержимому MCP-ответа.

    Для графиков возвращается пара «картинка + числовая выжимка»:
    пользователь видит изображение в чате, а модель получает точные числа
    для текстовых выводов.
    """
    if isinstance(result, PlotResult):
        return [
            ImageContent(type="image", data=result.png_base64, mimeType="image/png"),
            TextContent(
                type="text",
                text=json.dumps(result.without_image(), ensure_ascii=False, indent=2),
            ),
        ]

    if hasattr(result, "model_dump"):
        result = result.model_dump()

    if isinstance(result, str):
        return [TextContent(type="text", text=result)]

    return [TextContent(type="text", text=json.dumps(result, ensure_ascii=False, indent=2))]


def _wrap(spec: ToolSpec):
    """Оборачивает функцию инструмента, сохраняя её сигнатуру.

    Сигнатура критична: MCP SDK выводит из неё JSON Schema аргументов.

    Тонкость, стоившая отладки. Модули инструментов используют
    ``from __future__ import annotations``, поэтому аннотации хранятся
    строками. SDK вычисляет их через ``inspect.signature(fn, eval_str=True)``,
    то есть в пространстве имён *функции*. Обёртка же принадлежит этому
    модулю, а её ``__globals__`` подменить нельзя — и ``Literal`` из
    ``data_tools`` тут уже не разрешается.

    Поэтому сигнатура вычисляется заранее, с ``eval_str=True`` на исходной
    функции: в ``__signature__`` попадают настоящие типы, а не строки,
    и SDK больше ничего разрешать не требуется.
    """
    original = spec.fn

    @functools.wraps(original)
    def wrapper(*args: Any, **kwargs: Any) -> list[TextContent | ImageContent]:
        try:
            return _to_content(original(*args, **kwargs))
        except AnalyticsError as exc:
            # Именно ToolError, а не ValueError: SDK сохраняет текст только
            # у ToolError, всё остальное превращается в безликое
            # "Error executing tool <name>". Наши сообщения содержат подсказку,
            # по которой модель чинит вызов сама, — её нельзя терять.
            raise ToolError(str(exc)) from exc
        except (KeyError, ValueError) as exc:
            raise ToolError(str(exc)) from exc

    resolved = inspect.signature(original, eval_str=True)
    wrapper.__signature__ = resolved  # type: ignore[attr-defined]
    # Аннотации приводим в соответствие сигнатуре — на них смотрит pydantic.
    wrapper.__annotations__ = {
        name: parameter.annotation
        for name, parameter in resolved.parameters.items()
        if parameter.annotation is not inspect.Parameter.empty
    }
    return wrapper


def build_mcp_server() -> _Server:
    """Создаёт MCP-сервер и публикует в нём все инструменты из реестра."""
    server = _Server(
        name=SERVER_NAME,
        version=SERVER_VERSION,
        instructions=INSTRUCTIONS,
    )

    for spec in registry.all():
        server.add_tool(
            _wrap(spec),
            name=spec.name,
            description=spec.description,
            annotations=spec.mcp_annotations(),
            # Схему ответа не фиксируем: инструменты возвращают разнородный
            # контент (в том числе изображения), строгий outputSchema тут мешает.
            structured_output=False,
        )

    return server


def transport_security():
    """Настройки защиты транспорта.

    По умолчанию SDK включает защиту от DNS rebinding и пропускает только
    localhost. При работе через ngrok заголовок Host содержит внешний домен,
    поэтому его необходимо явно разрешить — иначе Claude получит отказ
    на этапе подключения коннектора.
    """
    from mcp.server.transport_security import TransportSecuritySettings

    # SDK умеет только маску порта (host:*), префиксные шаблоны вида
    # *.example.com не поддерживаются — поэтому домены задаются полностью.
    origins = [
        f"https://{host}" for host in MCP_ALLOWED_HOSTS
        if not host.startswith(("127.", "localhost"))
    ]
    origins += ["http://127.0.0.1:*", "http://localhost:*"]

    return TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=MCP_ALLOWED_HOSTS,
        allowed_origins=origins,
    )
