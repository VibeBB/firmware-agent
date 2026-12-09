from __future__ import annotations

import importlib
import io
import json
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest


@pytest.mark.parametrize(("tool", "deadline"), [("firmware_gates", 240), ("firmware_doctor", 240)])
def test_worker_deadline_and_container_cleanup(
    monkeypatch: pytest.MonkeyPatch, tool: str, deadline: int
) -> None:
    scripts = Path(__file__).resolve().parents[1] / "plugins/firmware/scripts"
    monkeypatch.setattr(sys, "path", [str(scripts), *sys.path])
    broker = importlib.import_module("workspace_broker")
    calls: list[tuple[list[str], int]] = []

    def run(command: list[str], *, timeout: int, **_kwargs: object) -> None:
        calls.append((command, timeout))
        if command[1] == "run":
            raise subprocess.TimeoutExpired(command, timeout)

    monkeypatch.setattr(broker.subprocess, "run", run)
    with pytest.raises(RuntimeError, match=f"{deadline}-second deadline"):
        broker.run_worker(["docker", "run", "--rm", "tools:test"], {"params": {"name": tool}})
    [(command, limit), (cleanup, cleanup_limit)] = calls
    assert limit == deadline
    assert command[2] == "--name"
    assert cleanup == ["docker", "rm", "-f", command[3]]
    assert cleanup_limit == 15
    assert limit + cleanup_limit < 300


@pytest.mark.parametrize(
    "selection",
    [
        "valid",
        "development_source",
        "checkout_source",
        "managed",
        "custom",
        "unregistered_managed",
        "other_state",
        "other",
        "missing",
        "invalid_type",
        "root",
        "home",
        "parent",
        "registry_parent",
        "configured_parent",
        "malformed",
        "symlink",
        "traversal",
        "unreadable",
    ],
)
def test_mcp_workspace_binding(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    selection: str,
) -> None:
    scripts = Path(__file__).resolve().parents[1] / "plugins/firmware/scripts"
    monkeypatch.setattr(sys, "path", [str(scripts), *sys.path])
    module: ModuleType = importlib.import_module("firmware_launcher")
    development = selection in {"development_source", "checkout_source"}

    def _checkout_layout(_root: Path) -> bool:
        return development

    monkeypatch.setattr(module, "_checkout_layout", _checkout_layout)
    checkout = tmp_path / "checkout"
    if selection == "checkout_source":
        plugin = checkout / "plugins/firmware"
        manifest = plugin / ".plugin/plugin.json"
        manifest.parent.mkdir(parents=True)
        manifest.write_text('{"version": "1.3.1"}', encoding="utf-8")
        monkeypatch.setattr(module, "__file__", str(plugin / "scripts/firmware_launcher.py"))
        monkeypatch.delenv("FIRMWARE_SRC", raising=False)
        cached_package = (
            tmp_path / "home/.openhands/cache/extensions/firmware-agent-old/src/firmware"
        )
        cached_package.mkdir(parents=True)
        (cached_package / "__init__.py").touch()
        source = checkout / "src"
    else:
        source = tmp_path / "override-src"
        monkeypatch.setenv("FIRMWARE_SRC", str(source))
    package = source / "firmware"
    package.mkdir(parents=True)
    (package / "__init__.py").touch()
    home = tmp_path / "home"
    workspace_parent = tmp_path / "projects"
    project = workspace_parent / "chosen workspace"
    other = workspace_parent / "other"
    state = tmp_path / "canvas-state" if selection == "custom" else home / ".openhands"
    registry_parent = state / "agent-canvas/workspaces"
    managed = registry_parent / "managed"
    unregistered_managed = registry_parent / "unregistered"
    other_state = home / ".openhands/plugins"
    for directory in (managed, unregistered_managed, other_state):
        directory.mkdir(parents=True)
    configured_parent = tmp_path / "configured-parent"
    for directory in (project, other, configured_parent):
        directory.mkdir(parents=True)
    alias = workspace_parent / "alias"
    alias.symlink_to(project, target_is_directory=True)
    registry = state / "workspaces.json"
    if selection != "unreadable":
        registry.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "workspaceParents": (
                        {"path": str(configured_parent)}
                        if selection == "malformed"
                        else [{"path": str(configured_parent)}]
                    ),
                    "workspaces": [
                        {"path": str(item)}
                        for item in (
                            project,
                            managed,
                            other_state,
                            home,
                            workspace_parent,
                            registry_parent,
                            configured_parent,
                            alias,
                            Path("/"),
                        )
                    ],
                }
            ),
            encoding="utf-8",
        )
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("OH_PERSISTENCE_DIR", raising=False)
    if selection == "custom":
        monkeypatch.setenv("OH_PERSISTENCE_DIR", str(state))
    monkeypatch.setenv("OPENHANDS_PROJECT_DIR", str(registry_parent))
    monkeypatch.chdir(registry_parent)
    choices: dict[str, object] = {
        "valid": str(project),
        "development_source": str(project),
        "checkout_source": str(project),
        "custom": str(managed),
        "managed": str(managed),
        "unregistered_managed": str(unregistered_managed),
        "other_state": str(other_state),
        "other": str(other),
        "invalid_type": 1,
        "root": "/",
        "home": str(home),
        "parent": str(workspace_parent),
        "registry_parent": str(registry_parent),
        "configured_parent": str(configured_parent),
        "malformed": str(project),
        "symlink": str(alias),
        "traversal": f"{project}/../{project.name}",
        "unreadable": str(project),
    }
    args = {} if selection == "missing" else {"workspace": choices[selection]}
    request = {
        "jsonrpc": "2.0",
        "id": 7,
        "method": "tools/call",
        "params": {"name": "probe", "arguments": args},
    }
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(request) + "\n"))
    monkeypatch.setattr(sys, "argv", ["firmware_launcher.py", "mcp_server"])
    launched: list[list[str]] = []
    pin: dict[str, object] = {"ref": "tools:test", "release_verified": not development}

    def image(_root: Path) -> dict[str, object]:
        return pin

    def user(*_args: object) -> str:
        return "1000:1000"

    def docker(_name: str) -> str:
        return "docker"

    def ready(*_args: object, **_kwargs: object) -> bool:
        return True

    monkeypatch.setattr(module.shutil, "which", docker)
    monkeypatch.setattr(module, "image_pin", image)
    monkeypatch.setattr(module, "_ensure_image", ready)
    monkeypatch.setattr(module, "_container_user", user)

    def run(command: list[str], message: dict[str, object]) -> dict[str, object]:
        launched.append(command)
        assert message["method"] == "tools/call"
        return {"content": []}

    monkeypatch.setattr(module.workspace_broker, "run_worker", run)
    assert module.main() == 0
    result = json.loads(capsys.readouterr().out)["result"]
    if selection in {"valid", "managed", "custom", "development_source", "checkout_source"}:
        project = managed if selection in {"managed", "custom"} else project
        assert result == {"content": []}
        [command] = launched
        assert command.count("--mount") == 1
        if development:
            container_source = module._CONTAINER_SRC
            assert command.count("-v") == 1
            assert command[command.index("-v") + 1] == f"{source}:{container_source}:ro"
            assert f"PYTHONPATH={container_source}" in command
        else:
            assert "-v" not in command
        assert (
            command[command.index("--mount") + 1] == f"type=bind,source={project},target={project}"
        )
        assert command[command.index("-w") + 1] == str(project)
        assert [item for item in command if item.startswith("OPENHANDS_PROJECT_DIR=")] == [
            f"OPENHANDS_PROJECT_DIR={project}"
        ]
        assert "firmware.mcp_server" in command
    else:
        assert not launched
        assert result["isError"] is True
        assert result["structuredContent"]["error_type"] == "WorkspaceError"
