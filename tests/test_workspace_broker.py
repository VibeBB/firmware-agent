from __future__ import annotations

import importlib
import io
import json
import sys
from pathlib import Path
from types import ModuleType

import pytest


@pytest.mark.parametrize(
    "selection",
    [
        "valid",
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
    home = tmp_path / "home"
    workspace_parent = tmp_path / "projects"
    project = workspace_parent / "chosen workspace"
    other = workspace_parent / "other"
    registry_parent = home / ".openhands/agent-canvas/workspaces"
    configured_parent = tmp_path / "configured-parent"
    for directory in (project, other, registry_parent, configured_parent):
        directory.mkdir(parents=True)
    alias = workspace_parent / "alias"
    alias.symlink_to(project, target_is_directory=True)
    registry = home / ".openhands/workspaces.json"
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
    monkeypatch.setenv("OPENHANDS_PROJECT_DIR", str(registry_parent))
    monkeypatch.chdir(registry_parent)
    choices: dict[str, object] = {
        "valid": str(project),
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
    pin: dict[str, object] = {"ref": "tools:test", "release_verified": True}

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
    if selection == "valid":
        assert result == {"content": []}
        [command] = launched
        assert command.count("--mount") == 1 and "-v" not in command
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
