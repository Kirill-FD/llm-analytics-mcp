#!/usr/bin/env python3
"""Интеграционная проверка обоих транспортов на живом сервере.

Поднимает uvicorn, дожидается готовности и проверяет:

* ``/health`` — сервер собрался, инструменты зарегистрированы;
* ``/openapi.json`` — спецификация валидна и содержит все операции;
* ``/tools/*`` — REST-вызов работает;
* ``/mcp`` — полный цикл MCP: initialize -> tools/list -> tools/call,
  включая возврат изображения.

Запуск::

    python scripts/integration_test.py
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BASE = "http://127.0.0.1:8765"
MCP_URL = f"{BASE}/mcp"

MCP_HEADERS = {
    "Content-Type": "application/json",
    # Обязательно оба типа: streamable HTTP допускает и JSON, и SSE.
    "Accept": "application/json, text/event-stream",
}


def post(url: str, payload: dict, headers: dict) -> dict:
    """Отправляет JSON-POST и разбирает ответ (в том числе SSE-обёртку)."""
    request = urllib.request.Request(
        url, data=json.dumps(payload).encode(), headers=headers, method="POST"
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        body = response.read().decode()

    # Streamable HTTP может вернуть SSE-кадр вместо чистого JSON.
    if body.startswith("event:") or body.startswith("data:"):
        for line in body.splitlines():
            if line.startswith("data: "):
                return json.loads(line[6:])
    return json.loads(body)


def get(url: str) -> dict:
    """GET с разбором JSON."""
    with urllib.request.urlopen(url, timeout=30) as response:
        return json.loads(response.read().decode())


def wait_ready(timeout: int = 45) -> None:
    """Ждёт, пока сервер начнёт отвечать на /health."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            get(f"{BASE}/health")
            return
        except (urllib.error.URLError, ConnectionError, OSError):
            time.sleep(0.7)
    raise SystemExit("Сервер не поднялся за отведённое время.")


def main() -> int:
    """Запускает сервер и прогоняет проверки."""
    env_path = str(REPO_ROOT / "src")
    process = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "analytics_mcp.app:app",
         "--host", "127.0.0.1", "--port", "8765", "--log-level", "warning"],
        cwd=REPO_ROOT,
        env={**os.environ, "PYTHONPATH": env_path},
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )

    try:
        wait_ready()

        print("[1] GET /health")
        health = get(f"{BASE}/health")
        print(f"    статус={health['status']} инструментов={health['tools']} "
              f"скиллов={health['skills']}")
        assert health["tools"] >= 10, "ожидалось не меньше 10 инструментов"

        print("\n[2] GET /openapi.json")
        spec = get(f"{BASE}/openapi.json")
        operations = [
            details["operationId"]
            for path, methods in spec["paths"].items()
            for method, details in methods.items()
            if path.startswith("/tools/")
        ]
        print(f"    версия OpenAPI={spec['openapi']} операций={len(operations)}")
        print(f"    {', '.join(sorted(operations))}")
        assert "load_data" in operations and "plot_trend" in operations

        print("\n[3] POST /tools/load_data (REST)")
        loaded = post(f"{BASE}/tools/load_data", {"source": "superstore_raw"},
                      {"Content-Type": "application/json"})
        dataset_id = loaded["dataset_id"]
        print(f"    dataset_id={dataset_id} строк={loaded['rows']}")

        print("\n[4] POST /tools/plot_trend (REST — картинка ссылкой)")
        chart = post(f"{BASE}/tools/plot_trend",
                     {"x_col": "Date", "y_col": "Sales", "dataset_id": dataset_id},
                     {"Content-Type": "application/json"})
        assert "png_base64" not in chart, "REST не должен возвращать base64"
        print(f"    url={chart['url']}")
        print(f"    тренд={chart['summary']['trend_direction']} "
              f"изменение={chart['summary']['change_pct']}%")

        print("\n[5] MCP initialize")
        init = post(MCP_URL, {
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "integration-test", "version": "1.0"},
            },
        }, MCP_HEADERS)
        info = init["result"]["serverInfo"]
        print(f"    сервер={info['name']} версия={info.get('version')}")
        print(f"    протокол={init['result']['protocolVersion']}")

        print("\n[6] MCP tools/list")
        listed = post(MCP_URL, {"jsonrpc": "2.0", "id": 2, "method": "tools/list",
                                "params": {}}, MCP_HEADERS)
        mcp_tools = listed["result"]["tools"]
        print(f"    инструментов={len(mcp_tools)}")
        for entry in mcp_tools:
            required = entry["inputSchema"].get("required", [])
            print(f"      {entry['name']:22s} обязательные: {required or '—'}")

        print("\n[7] MCP tools/call — load_data")
        called = post(MCP_URL, {
            "jsonrpc": "2.0", "id": 3, "method": "tools/call",
            "params": {"name": "load_data", "arguments": {"source": "superstore_raw"}},
        }, MCP_HEADERS)
        payload = json.loads(called["result"]["content"][0]["text"])
        mcp_dataset = payload["dataset_id"]
        print(f"    dataset_id={mcp_dataset} строк={payload['rows']}")
        print(f"    предупреждения: {payload['warnings']}")

        print("\n[8] MCP tools/call — plot_trend (картинка в ответе)")
        drawn = post(MCP_URL, {
            "jsonrpc": "2.0", "id": 4, "method": "tools/call",
            "params": {"name": "plot_trend", "arguments": {
                "x_col": "Date", "y_col": "Sales", "dataset_id": mcp_dataset}},
        }, MCP_HEADERS)
        content = drawn["result"]["content"]
        kinds = [block["type"] for block in content]
        image = next(block for block in content if block["type"] == "image")
        print(f"    блоков={kinds} mime={image['mimeType']} "
              f"размер base64={len(image['data']):,} байт")
        assert "image" in kinds, "MCP должен вернуть изображение"

        print("\n[9] MCP tools/call — ошибочный аргумент (проверка подсказки)")
        failed = post(MCP_URL, {
            "jsonrpc": "2.0", "id": 5, "method": "tools/call",
            "params": {"name": "plot_trend", "arguments": {
                "x_col": "НетТакойКолонки", "y_col": "Sales",
                "dataset_id": mcp_dataset}},
        }, MCP_HEADERS)
        error_text = failed["result"]["content"][0]["text"]
        print(f"    isError={failed['result'].get('isError')}")
        print(f"    текст: {error_text[:150]}…")
        assert "Доступные колонки" in error_text, "подсказка потеряна"

        print("\nВсе проверки пройдены.")
        return 0

    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()


if __name__ == "__main__":
    sys.exit(main())
