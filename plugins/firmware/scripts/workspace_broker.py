"""AgentCanvas registry validation and local MCP stdio routing."""

from __future__ import annotations

import json
import subprocess
import sys
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

from workspace_registry import WorkspaceError, registered_workspace

_PROTOCOLS = {"2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"}


def tool_error(kind: str, message: str) -> dict[str, object]:
    payload = {"verdict": "fail", "error_type": kind, "detail": message}
    return {
        "isError": True,
        "structuredContent": payload,
        "content": [{"type": "text", "text": json.dumps(payload)}],
    }


_WORKER = """
import asyncio, importlib, json, sys
from mcp import types

server = importlib.import_module(sys.argv[1])
handler = getattr(server, sys.argv[2])

async def dispatch():
    request = json.load(sys.stdin)
    if request["method"] == "tools/list":
        return (await server.list_tools(None, None)).model_dump(
            mode="json", by_alias=True, exclude_none=True)
    params = types.CallToolRequestParams.model_validate(request["params"])
    spec = next((tool for tool in server.tool_specs() if tool.name == params.name), None)
    if (spec is not None and params.arguments is not None
            and "workspace" not in spec.input_schema.get("properties", {})):
        params.arguments.pop("workspace", None)
    return (await handler(None, params)).model_dump(mode="json", by_alias=True, exclude_none=True)

print(json.dumps(asyncio.run(dispatch()), ensure_ascii=False))
"""


def worker_args(module: str, handler: str = "call_tool") -> list[str]:
    return ["-P", "-c", _WORKER, module, handler]


def workspace_args(workspace: Path | None) -> list[str]:
    directory = str(workspace) if workspace is not None else "/tmp"
    bind = (
        ["--mount", f"type=bind,source={directory},target={directory}"]
        if workspace is not None
        else []
    )
    return [*bind, "-w", directory, "-e", f"OPENHANDS_PROJECT_DIR={directory}"]


def plugin_version(plugin_root: Path) -> str:
    manifest: dict[str, Any] = json.loads(
        (plugin_root / ".plugin/plugin.json").read_text(encoding="utf-8")
    )
    return str(manifest["version"])


def run_worker(argv: list[str], request: dict[str, object]) -> dict[str, Any]:
    params = request.get("params")
    name = cast(dict[str, object], params).get("name") if isinstance(params, dict) else None
    timeout = 14_400 if isinstance(name, str) and name in {"firmware_gates"} else 900
    container = f"vibebb-firmware-worker-{uuid.uuid4().hex}" if argv[1:2] == ["run"] else None
    command = [*argv[:2], "--name", container, *argv[2:]] if container else argv
    try:
        completed = subprocess.run(
            command,
            input=json.dumps(request),
            stdout=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            check=False,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        if container is not None:
            try:
                subprocess.run(
                    [argv[0], "rm", "-f", container],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    check=False,
                    timeout=30,
                )
            except (OSError, subprocess.TimeoutExpired) as exc:
                raise RuntimeError(
                    f"tools worker exceeded its {timeout}-second deadline; "
                    f"could not confirm cleanup of {container}"
                ) from exc
        raise RuntimeError(f"tools worker exceeded its {timeout}-second deadline") from None
    if completed.returncode:
        raise RuntimeError(f"tools worker exited with status {completed.returncode}")
    result: object = json.loads(completed.stdout)
    if not isinstance(result, dict):
        raise RuntimeError("tools worker did not return an MCP object")
    return cast(dict[str, Any], result)


def serve(
    name: str,
    version: str,
    command: Callable[[Path | None], list[str]],
) -> int:
    tools: dict[str, Any] | None = None
    for line in sys.stdin:
        request_id: object = None
        response: dict[str, object]
        try:
            raw_request: object = json.loads(line)
            if not isinstance(raw_request, dict):
                raise ValueError("invalid MCP request")
            request = cast(dict[str, Any], raw_request)
            if request.get("jsonrpc") != "2.0":
                raise ValueError("invalid MCP request")
            if "id" not in request:
                continue
            request_id = request["id"]
            method = request.get("method")
            raw_params: object = request.get("params", {})
            if not isinstance(raw_params, dict):
                raise ValueError("MCP params must be an object")
            params = cast(dict[str, Any], raw_params)
            if method == "initialize":
                protocol = params.get("protocolVersion")
                result: object = {
                    "protocolVersion": (
                        protocol
                        if isinstance(protocol, str) and protocol in _PROTOCOLS
                        else "2025-11-25"
                    ),
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": name, "version": version},
                }
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                if tools is None:
                    listing = run_worker(command(None), {"method": method})
                    for tool in cast(list[dict[str, Any]], listing["tools"]):
                        schema = cast(dict[str, Any], tool["inputSchema"])
                        schema.setdefault("properties", {})["workspace"] = {
                            "type": "string",
                            "description": "Absolute path of a registered workspace.",
                        }
                        required = cast(list[str], schema.setdefault("required", []))
                        if "workspace" not in required:
                            required.append("workspace")
                    tools = listing
                result = tools
            elif method == "tools/call":
                raw_arguments: object = params.get("arguments", {})
                try:
                    if not isinstance(raw_arguments, dict):
                        raise WorkspaceError("tool arguments must be an object with a workspace")
                    arguments = cast(dict[str, object], raw_arguments)
                    workspace = registered_workspace(arguments.get("workspace"))
                    result = run_worker(
                        command(workspace),
                        {
                            "method": method,
                            "params": {
                                **params,
                                "arguments": {**arguments, "workspace": str(workspace)},
                            },
                        },
                    )
                except WorkspaceError as exc:
                    result = tool_error("WorkspaceError", str(exc))
                except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
                    result = tool_error("WorkerError", str(exc))
            else:
                response = {"error": {"code": -32601, "message": "unsupported MCP method"}}
                print(json.dumps({"jsonrpc": "2.0", "id": request_id, **response}), flush=True)
                continue
            response = {"result": result}
        except (OSError, RuntimeError, ValueError, KeyError, subprocess.SubprocessError) as exc:
            response = {"error": {"code": -32603, "message": str(exc)}}
        print(json.dumps({"jsonrpc": "2.0", "id": request_id, **response}), flush=True)
    return 0
