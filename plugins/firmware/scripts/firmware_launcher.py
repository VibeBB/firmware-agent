#!/usr/bin/env python3
"""Resolve the firmware package and tools image, then exec the entry point.

Plugin installs update the assets under plugins/firmware but do not install
the ``firmware`` Python package or the embedded toolchain. The launcher runs
every entry point inside the pinned firmware-tools image, mounting the
resolved source tree and the workspace so paths stay identical inside the
container. The container runs with ``--network none``: the image carries the
toolchains, PlatformIO platform and QEMU builds the gates need.

Source resolution order (first directory containing firmware/__init__.py wins):
  1. $FIRMWARE_SRC
  2. newest ~/.openhands/cache/extensions/firmware-agent-*/src
  3. /opt/firmware/src (firmware-tools image)
  4. <repo>/src when running from a repository checkout

Image resolution order (first hit wins):
  1. $FIRMWARE_TOOLS_IMAGE (full ref, e.g. ghcr.io/.../firmware-tools@sha256:...)
  2. <plugin>/tools-image.json or repo docker/image-digests.json
     (image + digest, falling back to image + tag)
  3. none resolvable -> fail closed: the plugin is Docker-only; the
     launcher reports a ``fail`` verdict and exits non-zero (exit 0 with
     ``--warn``)

Usage: mcp_server | prewarm | <firmware cli args...>. When ``--warn`` is
present (SessionStart doctor mode), launcher failures print a warning and
exit 0.

Launcher-side verification uses FIRMWARE_VERIFY_ATTESTATION=auto|require|off.
It verifies lock provenance before pulls and on every prewarm; normal use
does not re-verify an image that is already present locally.
"""

from __future__ import annotations

import contextlib
import json
import os
import pwd
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, NotRequired, TypedDict, cast

_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

import firmware_release_image  # noqa: E402
import workspace_broker  # noqa: E402

_MODULES = {"mcp_server": "firmware.mcp_server"}
_CONTAINER_SRC = "/plugin-src"
_ENV_PREFIXES = ("OPENHANDS_", "FIRMWARE_")
_ENV_KEYS = ("TMPDIR", "ESPRESSIF32_PLATFORM")
_INSPECT_TIMEOUT_S = 30
_DOCKER_INFO_TIMEOUT_S = 10
_PULL_TIMEOUT_S = 900
_CONTAINER_ENV = {
    "HOME": "/tmp",
    "TMPDIR": "/tmp",
    "XDG_CACHE_HOME": "/tmp/.cache",
    "XDG_CONFIG_HOME": "/tmp/.config",
}
_LOCK_KEY = "firmware_tools"
_ATTEST_TIMEOUT_S = 120
_GH_AUTH_TIMEOUT_S = 15
_VERIFY_ENV = "FIRMWARE_VERIFY_ATTESTATION"
_REPOSITORY = "VibeBB/firmware-agent"
_PUBLISH_FILE = ".github/workflows/publish-firmware-images.yml"


class ImagePin(TypedDict):
    release_verified: NotRequired[bool]
    ref: str
    image: str | None
    digest: str | None
    attestation: str | None


def _homes() -> list[Path]:
    homes = [Path.home()]
    try:
        real = Path(pwd.getpwuid(os.getuid()).pw_dir)
    except (KeyError, OSError):
        return homes
    if real != homes[0]:
        homes.append(real)
    return homes


def _cache_dirs(pattern: str) -> list[Path]:
    found: list[Path] = []
    for home in _homes():
        cache = home / ".openhands" / "cache" / "extensions"
        try:
            if cache.is_dir():
                found.extend(
                    sorted(cache.glob(pattern), key=lambda p: p.stat().st_mtime, reverse=True)
                )
        except OSError:
            pass
    return found


def _candidates(plugin_root: Path, *, prefer_checkout: bool = False) -> list[Path]:
    candidates: list[Path] = []
    env_src = os.environ.get("FIRMWARE_SRC")
    if env_src:
        candidates.append(Path(env_src))
    if prefer_checkout:
        candidates.append(plugin_root.parents[1] / "src")
    candidates += _cache_dirs("firmware-agent-*/src")
    candidates.append(Path("/opt/firmware/src"))
    candidates.append(plugin_root.parent.parent / "src")
    return candidates


def _checkout_layout(plugin_root: Path) -> bool:
    repo_root = plugin_root.parents[1]
    return (repo_root / ".git").exists() and (
        repo_root / "docker/firmware-tools.Dockerfile"
    ).is_file()


def resolve_source(plugin_root: Path, *, prefer_checkout: bool = False) -> Path | None:
    for candidate in _candidates(plugin_root, prefer_checkout=prefer_checkout):
        try:
            if (candidate / "firmware" / "__init__.py").is_file():
                return candidate.resolve()
        except OSError:
            continue
    return None


def _lock_entry_ref(lock_path: Path, key: str | None) -> ImagePin | None:
    try:
        data: Any = json.loads(lock_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    data = cast(dict[str, Any], data)
    entry = data.get(key) if key else data
    if not isinstance(entry, dict):
        return None
    entry = cast(dict[str, Any], entry)
    image = entry.get("image")
    if not isinstance(image, str) or not image:
        return None
    digest = entry.get("digest")
    digest = digest if isinstance(digest, str) and digest else None
    tag = entry.get("tag")
    tag = tag if isinstance(tag, str) and tag else None
    if digest is None and tag is None:
        return None
    attestation = entry.get("attestation")
    return {
        "ref": f"{image}@{digest}" if digest else f"{image}:{tag}",
        "image": image,
        "digest": digest,
        "attestation": attestation if isinstance(attestation, str) and attestation else None,
    }


def image_pin(plugin_root: Path) -> ImagePin | None:
    explicit = os.environ.get("FIRMWARE_TOOLS_IMAGE")
    if explicit:
        return {"ref": explicit, "image": None, "digest": None, "attestation": None}
    plugin_json = plugin_root / ".plugin/plugin.json"
    repo_root = plugin_root.parent.parent
    development = _checkout_layout(plugin_root)
    if plugin_json.is_file():
        image = (
            firmware_release_image.resolve_checkout(plugin_json, repo_root)
            if development
            else firmware_release_image.resolve_if_released(plugin_json)
        )
        if image is not None:
            return {
                "ref": f"{firmware_release_image.IMAGE}@{image.digest}",
                "image": firmware_release_image.IMAGE,
                "digest": image.digest,
                "attestation": None,
                "release_verified": True,
            }
    pin = _lock_entry_ref(plugin_root / "tools-image.json", None)
    if pin:
        return pin
    repo_dirs = [plugin_root.parent.parent, *_cache_dirs("firmware-agent-*")]
    for repo_dir in repo_dirs:
        pin = _lock_entry_ref(repo_dir / "docker" / "image-digests.json", _LOCK_KEY)
        if pin:
            return pin
    return None


def image_ref(plugin_root: Path) -> str | None:
    pin = image_pin(plugin_root)
    return pin["ref"] if pin is not None else None


def _inside_conversation_container() -> bool:
    """True when running inside an OpenHands docker conversation runtime.

    The runtime injects ``OH_PERSISTENCE_DIR``/``OH_RUNTIME_LAUNCHED_PROFILE``
    into each ``agent-server-conversation-*`` container, which carries no
    docker client — firmware tools then have nowhere to launch the pinned
    tools image. ``OH_CONVERSATION_RUNTIME`` is not usable as the signal:
    the runtime sets it to ``local`` inside the container itself.
    """
    if os.environ.get("OH_PERSISTENCE_DIR") or os.environ.get("OH_RUNTIME_LAUNCHED_PROFILE"):
        return True
    with contextlib.suppress(OSError):
        return Path.home() == Path("/var/openhands/.openhands")
    return False


def _attestation_mode() -> str:
    mode = os.environ.get(_VERIFY_ENV, "auto")
    if mode not in {"auto", "require", "off"}:
        raise ValueError(
            f"{_VERIFY_ENV} must be auto, require, or off (got {mode!r}); "
            f"usage: {_VERIFY_ENV}=auto|require|off"
        )
    return mode


def _run_timed(
    command: list[str],
    operation: str,
    timeout: int,
    **kwargs: Any,
) -> subprocess.CompletedProcess[str]:
    try:
        return cast(
            subprocess.CompletedProcess[str],
            subprocess.run(command, timeout=timeout, **kwargs),
        )
    except OSError as exc:
        raise RuntimeError(f"{operation} failed: {exc}") from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"{operation} timed out after {timeout}s") from exc


def _verify_attestation(pin: ImagePin, *, override: bool) -> None:
    if pin.get("release_verified", False):
        return
    mode = _attestation_mode()
    if mode == "off":
        return
    reason: str | None = None
    gh = shutil.which("gh")
    if override:
        reason = "tools image override has no lock attestation context"
    elif not pin["attestation"]:
        reason = "lock entry has no attestation"
    elif not pin["image"] or not pin["digest"]:
        reason = "lock entry has no digest"
    elif gh is None:
        reason = "gh is not on PATH"
    else:
        try:
            auth = _run_timed(
                [gh, "auth", "status"],
                "gh auth status",
                _GH_AUTH_TIMEOUT_S,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
        except RuntimeError:
            reason = "gh auth status failed"
        else:
            if auth.returncode != 0:
                reason = "gh auth status failed"
    if reason is not None:
        if mode == "require":
            raise RuntimeError(f"attestation verification required but {reason}")
        print(f"firmware_launcher: attestation verification skipped: {reason}", file=sys.stderr)
        return
    assert gh is not None
    assert pin["image"] is not None and pin["digest"] is not None
    result = _run_timed(
        [
            gh,
            "attestation",
            "verify",
            f"oci://{pin['image']}@{pin['digest']}",
            "--repo",
            _REPOSITORY,
            "--signer-workflow",
            f"{_REPOSITORY}/{_PUBLISH_FILE}",
        ],
        "gh attestation verify",
        _ATTEST_TIMEOUT_S,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(f"attestation verification failed for {pin['image']}@{pin['digest']}")


def _ensure_image(
    image: ImagePin | str,
    *,
    pull: bool,
    prewarm: bool = False,
    override: bool = False,
) -> None:
    if isinstance(image, str):
        pin: ImagePin = {"ref": image, "image": None, "digest": None, "attestation": None}
        override = True
    else:
        pin = image
    ref = pin["ref"]
    docker = shutil.which("docker")
    if docker is None:
        detail = f"docker not found on PATH (tools image {ref} is pinned)"
        if _inside_conversation_container():
            detail += (
                " — this appears to be an OpenHands docker conversation "
                "container, which cannot launch tool containers; set the "
                "conversation runtime to local (Agent Canvas -> Settings -> "
                "Application) and start a new conversation"
            )
        raise RuntimeError(detail)
    if prewarm:
        _verify_attestation(pin, override=override)
    try:
        inspect = subprocess.run(
            [docker, "image", "inspect", ref],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
            timeout=_INSPECT_TIMEOUT_S,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"docker image inspect timed out after {_INSPECT_TIMEOUT_S}s") from exc
    if inspect.returncode == 0:
        return
    if not pull:
        raise RuntimeError(
            f"firmware tools image {ref} not pulled locally; "
            "run 'firmware_launcher.py prewarm' to fetch it"
        )
    if not prewarm:
        _verify_attestation(pin, override=override)
    print(f"firmware_launcher: pulling tools image {ref}", file=sys.stderr)
    try:
        pulled = subprocess.run(
            [docker, "pull", ref],
            check=False,
            stdout=subprocess.DEVNULL,
            timeout=_PULL_TIMEOUT_S,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"docker pull timed out after {_PULL_TIMEOUT_S}s") from exc
    if pulled.returncode != 0:
        raise RuntimeError(f"firmware tools image {ref} not present locally and pull failed")


def _docker_info_security_options() -> str | None:
    """Return `docker info` security options, or None when unavailable."""
    docker = shutil.which("docker")
    if docker is None:
        return None
    try:
        result = subprocess.run(
            [docker, "info", "-f", "{{json .SecurityOptions}}"],
            capture_output=True,
            text=True,
            timeout=_DOCKER_INFO_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout if result.returncode == 0 else None


def _container_user() -> str:
    """uid:gid to run the tools container as.

    On rootless Docker the host uid maps to an unmapped subuid inside the
    container user namespace, so bind-mounted workspace writes fail. There
    container root (0:0) maps back to the daemon's owner — the invoking
    user — so 0:0 keeps writes working without weakening isolation (the
    container stays read-only/cap-dropped). On rootful Docker keep the host
    uid so artifacts stay user-owned.
    """
    if "name=rootless" in (_docker_info_security_options() or ""):
        return "0:0"
    return f"{os.getuid()}:{os.getgid()}"


def _image_espressif_platform(image: str) -> str:
    """Espressif platform baked into the tools image, or "" when unknown."""
    docker = shutil.which("docker")
    if docker is None:
        return ""
    try:
        result = subprocess.run(
            [
                docker,
                "image",
                "inspect",
                image,
                "--format",
                '{{index .Config.Labels "firmware.espressif32.platform"}}',
            ],
            capture_output=True,
            text=True,
            timeout=_INSPECT_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    if result.returncode != 0:
        return ""
    return result.stdout.strip()


def docker_argv(
    image: str,
    source: Path | None,
    inner_argv: list[str],
    *,
    broker: bool = False,
    workspace_path: Path | None = None,
) -> list[str]:
    workdir = os.environ.get("OPENHANDS_PROJECT_DIR") or os.getcwd()
    cwd = Path.cwd()
    inside = cwd == Path(workdir) or Path(workdir) in cwd.parents
    argv = [
        "docker",
        "run",
        "--rm",
        "--init",
        "-i",
        "--network",
        "none",
        "--cap-drop",
        "ALL",
        "--security-opt",
        "no-new-privileges",
        "--user",
        _container_user(),
        *(
            workspace_broker.workspace_args(workspace_path)
            if broker
            else [
                "-v",
                f"{workdir}:{workdir}",
                "-w",
                str(cwd) if inside else workdir,
            ]
        ),
    ]
    if not broker:
        argv += ["-e", f"OPENHANDS_PROJECT_DIR={workdir}"]
    if source is not None:
        argv += ["-v", f"{source}:{_CONTAINER_SRC}:ro", "-e", f"PYTHONPATH={_CONTAINER_SRC}"]
    for key, value in os.environ.items():
        if key == "OPENHANDS_PROJECT_DIR":
            continue
        if key in _ENV_KEYS or any(key.startswith(p) for p in _ENV_PREFIXES):
            argv += ["-e", f"{key}={value}"]
    for key, value in _CONTAINER_ENV.items():
        argv += ["-e", f"{key}={value}"]
    if "ESPRESSIF32_PLATFORM" not in os.environ:
        espressif_platform = _image_espressif_platform(image)
        if espressif_platform:
            argv += ["-e", f"ESPRESSIF32_PLATFORM={espressif_platform}"]
    return [*argv, image, *inner_argv]


def inner_argv(argv: list[str], python: str = "python") -> list[str]:
    if argv[0] in _MODULES:
        return [python, "-m", _MODULES[argv[0]], *argv[1:]]
    return [python, "-m", "firmware.cli", *argv]


def _warn_or_die(message: str, argv: list[str]) -> int:
    if "--warn" in argv:
        print(f"warn: {message}", file=sys.stderr)
        print(json.dumps({"verdict": "fail", "detail": message}))
        return 0
    print(f"firmware_launcher: {message}", file=sys.stderr)
    return 1


def _no_image(argv: list[str]) -> int:
    """Fail closed when no firmware-tools image is pinned: the plugin is Docker-only."""
    message = (
        "no firmware-tools image pinned; the plugin is Docker-only "
        "(set FIRMWARE_TOOLS_IMAGE or pin tools-image.json / docker/image-digests.json)"
    )
    print(json.dumps({"verdict": "fail", "error": message}))
    if "--warn" in argv:
        print(f"warn: {message}", file=sys.stderr)
        return 0
    print(f"firmware_launcher: {message}", file=sys.stderr)
    return 1


def _serve_mcp() -> int:
    plugin_root = Path(__file__).resolve().parents[1]
    source = (
        resolve_source(plugin_root, prefer_checkout=True) if _checkout_layout(plugin_root) else None
    )

    def command(workspace: Path | None) -> list[str]:
        docker = shutil.which("docker")
        if docker is None:
            raise RuntimeError("MCP tools require Docker on PATH")
        pin = image_pin(plugin_root)
        if pin is None:
            raise RuntimeError("no tools image is pinned")
        image = pin["ref"]
        _ensure_image(pin, pull=True, override=bool(os.environ.get("FIRMWARE_TOOLS_IMAGE")))
        return docker_argv(
            image,
            None if pin.get("release_verified") else source,
            ["python", *workspace_broker.worker_args(_MODULES["mcp_server"])],
            broker=True,
            workspace_path=workspace,
        )

    return workspace_broker.serve("firmware", workspace_broker.plugin_version(plugin_root), command)


def main() -> int:
    argv = sys.argv[1:]
    if argv and argv[0] == "mcp_server":
        return _serve_mcp()
    if not argv:
        print(
            "usage: firmware_launcher.py {mcp_server|prewarm|<firmware cli args...>}",
            file=sys.stderr,
        )
        return 2
    try:
        _attestation_mode()
    except ValueError as exc:
        print(f"firmware_launcher: {exc}", file=sys.stderr)
        return 2
    plugin_root = Path(__file__).resolve().parents[1]
    source = resolve_source(plugin_root)
    if shutil.which("docker") is None:
        detail = "docker not found on PATH"
        if _inside_conversation_container():
            detail += (
                " — this appears to be an OpenHands docker conversation "
                "container, which cannot launch tool containers; set the "
                "conversation runtime to local (Agent Canvas -> Settings -> "
                "Application) and start a new conversation"
            )
        return _warn_or_die(detail, argv)
    try:
        pin = image_pin(plugin_root)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        return _warn_or_die(f"cannot verify release image metadata: {exc}", argv)
    ref = pin["ref"] if pin is not None else None
    if ref is None:
        return _no_image(argv)
    assert pin is not None
    try:
        _ensure_image(
            pin,
            pull="--warn" not in argv,
            prewarm=argv[0] == "prewarm",
            override=bool(os.environ.get("FIRMWARE_TOOLS_IMAGE")),
        )
    except RuntimeError as exc:
        return _warn_or_die(str(exc), argv)
    if argv[0] == "prewarm":
        print(f"firmware_launcher: tools image ready: {ref}")
        return 0
    os.execvp("docker", docker_argv(ref, source, inner_argv(argv)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
