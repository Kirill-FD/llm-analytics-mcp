#!/usr/bin/env python3
"""Интеграционная проверка обоих транспортов на живом сервере.

Поднимает uvicorn во временном процессе, выполняет полное MCP-рукопожатие
(initialize -> notifications/initialized -> tools/list -> tools/call),
проверяет REST-эндпоинт и выгружает OpenAPI-спецификацию. По завершении
сервер гасится.

Запуск::

    python scripts/test_server.py
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BASE = "http://127.0.0.1:8000"
MCP_URL = f"{BASE}/mcp"

MCP_HEADERS = {
    "Content-Type": "application/json",
    # Streamable HTTP допускает оба формата ответа — заявляем поддержку обоих.
    "Accept": "application/json, text/event-stream",
}


def post(url: str, payload: dict, headers: dict) -> tuple[int, str]:
    """POST-запрос, возвращающий код и тело ответа."""
    request = urllib.request.Request(
        url, data=json.dumps(payload).encode(), headers=headers, method="POST"
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, response.read().decode()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode()


def parse_rpc(body: str) -> dict:
    """Разбирает ответ, приходящий либо как JSON, либо как SSE-поток."""
    body = body.strip()
    if body.startswith("data:"):
        for line in body.splitlines():
            if line.startswith("data:"):
                return json.loads(line[5:].strip())
    return json.loads(body)


def wait_for_server(timeout: float = 60.0) -> dict:
    """Ждёт готовности /health."""
    deadline = time.time() + timeout
    last_error = ""
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"{BASE}/health", timeout=5) as response:
                return json.loads(response.read().decode())
        except Exception as exc:  # noqa: BLE001
            last_error = str(exc)
            time.sleep(1.5)
    raise RuntimeError(f"Сервер не поднялся за {timeout}s. Последняя ошибка: {last_error}")


def main() -> int:
    """Прогоняет проверки и возвращает код выхода."""
    env = {**os.environ, "PYTHONPATH": str(REPO_ROOT / "src")}
    log = open("/tmp/test_server.log", "w")  # noqa: SIM115
    server = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "analytics_mcp.app:app",
         "--host", "127.0.0.1", "--port", "8000", "--log-level", "warning"],
        cwd=REPO_ROOT, env=env, stdout=log, stderr=subprocess.STDOUT,
    )

    failures: list[str] = []
    try:
        health = wait_for_server()
        print(f"[health]  ok · инструментов: {health['tools']} · "
              f"скиллов: {health['skills']}")

        # --- MCP: initialize -------------------------------------------------
        status, body = post(MCP_URL, {
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "selftest", "version": "1.0"},
            },
        }, MCP_HEADERS)

        if status != 200:
            failures.append(f"initialize вернул {status}: {body[:300]}")
            print(f"[mcp]     initialize FAILED {status}")
        else:
            info = parse_rpc(body)["result"]["serverInfo"]
            print(f"[mcp]     initialize ok · {info['name']} v{info.get('version', '?')}")

        # Уведомление о завершении рукопожатия — обязательный шаг протокола.
        post(MCP_URL, {"jsonrpc": "2.0", "method": "notifications/initialized"},
             MCP_HEADERS)

        # --- MCP: tools/list -------------------------------------------------
        status, body = post(MCP_URL, {
            "jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {},
        }, MCP_HEADERS)
        tools = parse_rpc(body).get("result", {}).get("tools", [])
        print(f"[mcp]     tools/list ok · {len(tools)} инструментов")
        for tool in tools:
            required = tool.get("inputSchema", {}).get("required", [])
            print(f"            · {tool['name']:22s} required={required}")
        if len(tools) < 10:
            failures.append(f"ожидалось >=10 инструментов, получено {len(tools)}")

        # --- MCP: tools/call (данные) ---------------------------------------
        status, body = post(MCP_URL, {
            "jsonrpc": "2.0", "id": 3, "method": "tools/call",
            "params": {"name": "load_data", "arguments": {"source": "superstore_raw"}},
        }, MCP_HEADERS)
        result = parse_rpc(body).get("result", {})
        payload = json.loads(result["content"][0]["text"])
        dataset_id = payload["dataset_id"]
        print(f"[mcp]     load_data ok · {dataset_id} · "
              f"{payload['rows']} строк · warnings={len(payload['warnings'])}")

        # --- MCP: tools/call (график -> картинка в ответе) -------------------
        status, body = post(MCP_URL, {
            "jsonrpc": "2.0", "id": 4, "method": "tools/call",
            "params": {"name": "plot_trend", "arguments": {
                "x_col": "Date", "y_col": "Sales", "dataset_id": dataset_id,
                "freq": "ME"}},
        }, MCP_HEADERS)
        content = parse_rpc(body).get("result", {}).get("content", [])
        kinds = [block["type"] for block in content]
        print(f"[mcp]     plot_trend ok · блоки ответа: {kinds}")
        if "image" not in kinds:
            failures.append("график не вернул image-блок — картинка не отрисуется в чате")
        else:
            image_block = next(b for b in content if b["type"] == "image")
            print(f"            · PNG {len(image_block['data']) // 1024} KB, "
                  f"{image_block['mimeType']}")

        # --- MCP: ошибка с подсказкой ---------------------------------------
        status, body = post(MCP_URL, {
            "jsonrpc": "2.0", "id": 5, "method": "tools/call",
            "params": {"name": "plot_trend", "arguments": {
                "x_col": "НетТакой", "y_col": "Sales", "dataset_id": dataset_id}},
        }, MCP_HEADERS)
        parsed = parse_rpc(body).get("result", {})
        text = json.dumps(parsed, ensure_ascii=False)
        print(f"[mcp]     ошибка обработана · isError={parsed.get('isError')} · "
              f"подсказка в тексте: {'Доступные колонки' in text}")

        # --- REST ------------------------------------------------------------
        status, body = post(f"{BASE}/tools/describe_system", {},
                            {"Content-Type": "application/json"})
        system = json.loads(body)
        print(f"[rest]    describe_system ok · {system['counts']}")

        status, body = post(f"{BASE}/tools/plot_distribution",
                            {"col": "Sales", "dataset_id": dataset_id},
                            {"Content-Type": "application/json"})
        distribution = json.loads(body)
        has_base64 = "png_base64" in distribution
        print(f"[rest]    plot_distribution ok · url={distribution['url'][:52]}… · "
              f"base64 вырезан: {not has_base64}")
        if has_base64:
            failures.append("REST вернул base64 — ответ Action будет переполнен")

        # --- OpenAPI ---------------------------------------------------------
        with urllib.request.urlopen(f"{BASE}/openapi.json", timeout=20) as response:
            spec = json.loads(response.read().decode())
        paths = [p for p in spec["paths"] if p.startswith("/tools/")]
        spec_path = REPO_ROOT / "openapi.json"
        spec_path.write_text(json.dumps(spec, ensure_ascii=False, indent=2),
                             encoding="utf-8")
        print(f"[openapi] выгружено · операций: {len(paths)} · "
              f"{spec_path.name} ({spec_path.stat().st_size // 1024} KB)")

        # --- Статика ---------------------------------------------------------
        static_url = distribution["url"].replace("http://127.0.0.1:8000", BASE)
        with urllib.request.urlopen(static_url, timeout=20) as response:
            size = len(response.read())
        print(f"[static]  PNG отдаётся по ссылке · {size // 1024} KB")

    finally:
        server.terminate()
        try:
            server.wait(timeout=15)
        except subprocess.TimeoutExpired:
            server.kill()
        log.close()

    print()
    if failures:
        print("ПРОВЕРКА НЕ ПРОЙДЕНА:")
        for failure in failures:
            print(f"  ✗ {failure}")
        return 1

    print("Все проверки пройдены: MCP и REST работают, OpenAPI выгружен.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
