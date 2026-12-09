from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import mcp.types
import pytest

from firmware import cli, mcp_server, service


def _call_result(name: str, arguments: dict[str, object]) -> mcp.types.CallToolResult:
    async def invoke() -> mcp.types.CallToolResult:
        result = await mcp_server.call_tool(
            None, mcp.types.CallToolRequestParams(name=name, arguments=arguments)
        )
        assert isinstance(result, mcp.types.CallToolResult)
        return result

    return asyncio.run(invoke())


def _payload(result: mcp.types.CallToolResult) -> dict[str, Any]:
    assert isinstance(result.content[0], mcp.types.TextContent)
    return json.loads(result.content[0].text)


def test_profile_summary_and_full_profile(capsys: pytest.CaptureFixture[str]) -> None:
    arguments: dict[str, object] = {"profile": "rp2040"}
    summary = _payload(_call_result("firmware_profile", arguments))
    full = _payload(_call_result("firmware_profile", {**arguments, "full": True}))
    assert summary["verdict"] == full["verdict"] == "pass"
    assert "pads" not in summary
    assert summary["pad_count"] == len(full["pads"])
    assert cli.main(["profile", "rp2040", "--summary"]) == 0
    assert json.loads(capsys.readouterr().out) == summary
    assert cli.main(["profile", "rp2040"]) == 0
    assert json.loads(capsys.readouterr().out) == full


def test_unknown_tool_returns_transport_error() -> None:
    result = _call_result("firmware_missing", {})
    assert result.is_error is True
    assert _payload(result) == {
        "verdict": "fail",
        "detail": "unknown tool firmware_missing",
    }


def test_handler_exception_returns_transport_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_doctor() -> service.Json:
        raise RuntimeError("handler failed")

    monkeypatch.setattr(service, "doctor_payload", fail_doctor)
    result = _call_result("firmware_doctor", {})
    assert result.is_error is True
    assert _payload(result) == {
        "verdict": "fail",
        "detail": "firmware_doctor error: handler failed",
    }


def test_gate_failure_is_not_a_transport_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail_validation(_contract_path: Path) -> service.Json:
        return {"verdict": "fail", "stage": "schema", "detail": "invalid"}

    monkeypatch.setattr(service, "validate_payload", fail_validation)
    result = _call_result("firmware_validate", {"contract_path": "contract.fw.json"})
    assert result.is_error is False
    assert _payload(result)["verdict"] == "fail"


def test_mcp_rejects_path_outside_workspace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENHANDS_PROJECT_DIR", str(tmp_path))
    result = _call_result("firmware_validate", {"contract_path": "../outside.fw.json"})
    assert result.is_error is True
    assert "path is outside the workspace" in _payload(result)["detail"]


def test_mcp_contains_relative_input_and_output_paths(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENHANDS_PROJECT_DIR", str(tmp_path))
    selected = tmp_path / "selected"
    selected.mkdir()
    captured: dict[str, Path | None] = {}

    def capture_gates(
        contract_path: Path, out_dir: Path | None, *, full: bool, root: Path | None = None
    ) -> service.Json:
        captured["contract"] = contract_path
        captured["out_dir"] = out_dir
        assert root == selected
        assert full is False
        return {"verdict": "unknown"}

    monkeypatch.setattr(service, "gates_payload", capture_gates)
    result = _call_result(
        "firmware_check",
        {
            "workspace": str(selected),
            "contract_path": "contracts/device.fw.json",
            "out_dir": "reports",
        },
    )
    assert result.is_error is False
    assert captured == {
        "contract": selected / "contracts" / "device.fw.json",
        "out_dir": selected / "reports",
    }


def test_mcp_resolves_elf_path_from_contract_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENHANDS_PROJECT_DIR", str(tmp_path))
    captured: dict[str, str | None] = {}

    def capture_debug(
        _contract_path: Path,
        _simulation: str,
        elf: str | None,
        _breaks: list[str],
        _prints: list[str],
        _out_dir: Path | None,
    ) -> service.Json:
        captured["elf"] = elf
        return {"verdict": "unknown"}

    monkeypatch.setattr(service, "debug_payload", capture_debug)
    result = _call_result(
        "firmware_debug",
        {
            "workspace": str(tmp_path),
            "contract_path": "projects/device.fw.json",
            "simulation": "startup",
            "elf": "build/device.elf",
        },
    )
    assert result.is_error is False
    assert captured == {"elf": str(tmp_path / "projects" / "build" / "device.elf")}


def test_report_writer_requires_workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENHANDS_PROJECT_DIR", str(tmp_path))
    result = _call_result("firmware_check", {"contract_path": "design.json"})
    assert result.is_error is True
    assert any(
        "'workspace' is a required property" in block.text
        for block in result.content
        if isinstance(block, mcp.types.TextContent)
    )
