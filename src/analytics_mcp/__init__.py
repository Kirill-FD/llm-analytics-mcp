"""analytics_mcp — аналитический MCP-сервер со скиллами.

Пакет собран из четырёх слоёв:

* ``core``       — реестр инструментов, хранилище датасетов, модели;
* ``skills``     — бизнес-логика этапов анализа;
* ``tools``      — тонкие обёртки скиллов, публикуемые наружу;
* ``transports`` — адаптеры под MCP (для Claude) и REST/OpenAPI (для GPT Action).
"""

from analytics_mcp.config import SERVER_NAME, SERVER_VERSION

__version__ = SERVER_VERSION
__all__ = ["SERVER_NAME", "SERVER_VERSION", "__version__"]
