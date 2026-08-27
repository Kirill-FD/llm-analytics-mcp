"""Точка сборки приложения: один процесс, два транспорта.

Порядок монтирования важен. Starlette подбирает маршруты по очереди,
а MCP-приложение монтируется в корень, поэтому оно добавляется последним —
иначе оно перехватило бы ``/health``, ``/docs`` и статику.

Ещё одна тонкость: у вложенного ASGI-приложения не запускается собственный
lifespan. Session manager MCP приходится поднимать вручную в lifespan
родительского FastAPI — без этого MCP-эндпоинт вернёт ошибку на первом же
запросе.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any, AsyncIterator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import JSONResponse

from analytics_mcp import tools
from analytics_mcp.config import (
    RUNTIME_DIR,
    SERVER_NAME,
    SERVER_VERSION,
    STATIC_URL_PREFIX,
    ensure_runtime_dirs,
)
from analytics_mcp.core.registry import registry
from analytics_mcp.skills.base import skill_registry
from analytics_mcp.transports.mcp_server import build_mcp_server, transport_security
from analytics_mcp.transports.rest_api import build_router

DESCRIPTION = """
Аналитический сервер: загрузка табличных данных, очистка, построение графиков
и сборка отчёта. Инструменты доступны по двум протоколам одновременно:

* **MCP** (`/mcp`) — для Claude и других MCP-совместимых клиентов;
* **REST** (`/tools/*`) — для ChatGPT Custom GPT Action по OpenAPI-спецификации.
"""


def create_app() -> FastAPI:
    """Собирает ASGI-приложение со всеми транспортами."""
    ensure_runtime_dirs()

    # Плагинная загрузка: импорт модулей регистрирует инструменты в реестре.
    loaded_modules = tools.load_all()

    mcp_server = build_mcp_server()
    mcp_app = mcp_server.streamable_http_app(
        streamable_http_path="/mcp",
        stateless_http=True,   # без серверных сессий — проще и устойчивее за туннелем
        json_response=True,    # обычный JSON вместо SSE: дружелюбнее к ngrok
        transport_security=transport_security(),
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        """Поднимает session manager MCP на всё время жизни процесса."""
        async with mcp_server.session_manager.run():
            yield

    app = FastAPI(
        title=f"{SERVER_NAME} — Analytics MCP Server",
        version=SERVER_VERSION,
        description=DESCRIPTION,
        lifespan=lifespan,
        servers=[{"url": _server_url(), "description": "Публичный адрес сервера"}],
    )

    # Custom GPT Action обращается к серверу из браузера — нужен CORS.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["GET", "POST", "OPTIONS", "DELETE"],
        allow_headers=["*"],
        expose_headers=["mcp-session-id"],
    )

    @app.get("/health", tags=["service"], summary="Проверка живости сервера")
    def health() -> dict[str, Any]:
        """Возвращает статус сервера и состав зарегистрированных компонентов."""
        return {
            "status": "ok",
            "server": SERVER_NAME,
            "version": SERVER_VERSION,
            "tools": len(registry),
            "skills": len(skill_registry),
            "tool_modules": loaded_modules,
            "endpoints": {"mcp": "/mcp", "rest": "/tools/*", "openapi": "/openapi.json"},
        }

    @app.get("/.well-known/oauth-authorization-server", include_in_schema=False)
    @app.get("/.well-known/oauth-protected-resource", include_in_schema=False)
    @app.get("/.well-known/openid-configuration", include_in_schema=False)
    def no_oauth() -> JSONResponse:
        """Сервер работает без авторизации.

        MCP-клиенты опрашивают эти адреса при подключении. Явный 404
        сообщает им, что сервис авторизации отсутствует, — иначе клиент
        может принять произвольный ответ за OAuth-метаданные и уйти
        в регистрацию.
        """
        return JSONResponse({"detail": "no auth configured"}, status_code=404)

    app.include_router(build_router())

    # Раздача сгенерированных графиков и отчётов.
    app.mount(STATIC_URL_PREFIX, StaticFiles(directory=RUNTIME_DIR), name="static")

    # MCP монтируется последним — он занимает корневой путь.
    app.mount("/", mcp_app)

    return app


def _server_url() -> str:
    """Адрес сервера для блока ``servers`` в OpenAPI."""
    from analytics_mcp.config import PUBLIC_BASE_URL

    return PUBLIC_BASE_URL


app = create_app()
