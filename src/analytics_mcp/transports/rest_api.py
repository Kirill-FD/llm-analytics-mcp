"""REST-транспорт — канал интеграции с ChatGPT Custom GPT Action.

Маршруты создаются динамически из того же реестра инструментов, что
использует MCP. Один источник истины — два протокола: добавленный
инструмент появляется сразу в обоих, включая OpenAPI-спецификацию.

Отличие от MCP: Action не умеет показывать изображение внутри ответа,
поэтому график отдаётся ссылкой, а base64 из ответа вырезается.
"""

from __future__ import annotations

from typing import Any, Callable

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from analytics_mcp.core.errors import AnalyticsError
from analytics_mcp.core.models import PlotResult
from analytics_mcp.core.registry import ToolSpec, registry


def _make_endpoint(spec: ToolSpec, args_model: type[BaseModel]) -> Callable[..., Any]:
    """Строит обработчик FastAPI для одного инструмента."""

    def endpoint(payload):  # type: ignore[no-untyped-def]
        try:
            result = spec.fn(**payload.model_dump(exclude_unset=False))
        except AnalyticsError as exc:
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
        except (KeyError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        if isinstance(result, PlotResult):
            # Ссылка вместо base64: у Action нет способа отрисовать
            # изображение из тела ответа, а объём payload жёстко ограничен.
            return {
                **result.without_image(),
                "render_hint": (
                    "Вставьте картинку в ответ пользователю через Markdown: "
                    f"![{result.title}]({result.url})"
                ),
            }
        if hasattr(result, "model_dump"):
            return result.model_dump()
        return result if isinstance(result, dict) else {"result": result}

    # Аннотация проставляется объектом, а не через синтаксис `payload: args_model`.
    # В модуле включён `from __future__ import annotations`, поэтому аннотация
    # осталась бы строкой "args_model", которую FastAPI разрешить не может:
    # параметр молча уехал бы в query, а тело запроса перестало читаться.
    endpoint.__annotations__ = {"payload": args_model, "return": dict}
    endpoint.__name__ = spec.name
    endpoint.__doc__ = spec.description
    return endpoint


def build_router() -> APIRouter:
    """Собирает роутер со всеми инструментами реестра."""
    router = APIRouter(prefix="/tools", tags=["tools"])

    for spec in registry.all():
        args_model = spec.args_model()
        summary = spec.title or spec.name
        # Первая строка докстринга — краткое описание операции в OpenAPI.
        description = (spec.description or "").strip()

        router.add_api_route(
            f"/{spec.name}",
            _make_endpoint(spec, args_model),
            methods=["POST"],
            name=spec.name,
            operation_id=spec.name,
            summary=summary,
            description=description,
            response_model=None,
        )

    return router
