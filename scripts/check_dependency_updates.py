#!/usr/bin/env python3
"""Report dependency updates without modifying repository source files.

Surfaces checked: direct/dev PyPI dependencies (compared against the
resolved versions in uv.lock), uv.lock transitive drift via
`uv lock --upgrade --dry-run`, the uv required-version pin, GitHub Actions
`uses:` pins (40-char SHA + version comment, including subpath actions
such as owner/repo/sub/path@sha), `uvx` tool pins in workflows,
direct-download pins in workflows (PyPI wheel filenames,
github.com release-asset URLs, and trivy `version:` inputs on
aquasecurity actions),
Docker ARG pins in docker/*.Dockerfile, the Docker base image tag,
`git clone --branch` pins inside workflows (e.g. the pinned Lynis
checkout in container-audit.yml), and the
Python minor versions referenced by the repo (pyproject requires-python,
Dockerfile `uv python install`, CI matrix) against the latest stable CPython
minor.

Renders a per-surface markdown report (and optionally JSON). Deferrals live
in scripts/dependency_update_deferrals.json; see docs/dependency-updates.md
for the update procedure.
"""

from __future__ import annotations

import argparse
import io
import json
import re
import subprocess
import sys
import tarfile
import tomllib
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from datetime import date
from pathlib import Path
from typing import Any, cast
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]

HTTP_TIMEOUT_SECONDS = 30
SUBPROCESS_TIMEOUT_SECONDS = 120

DEPENDENCY_SURFACES = (
    "pypi",
    "pypi-lock",
    "uv-pin",
    "python-version",
    "github-actions",
    "pypi-uvx",
    "docker-arg",
    "manifest",
    "docker-base",
    "git-clone",
    "direct-download",
    "bundled",
)

FetchJson = Callable[[str], Any]
RunUv = Callable[[list[str], Path], str]
ListRemoteTags = Callable[[str], list[str]]


@dataclass(frozen=True)
class DependencyStatus:
    surface: str
    name: str
    current: str
    latest: str
    source: str
    outdated: bool
    note: str = ""
    deferred: bool = False
    fetch_failed: bool = False


@dataclass(frozen=True)
class DependencyDeferral:
    surface: str
    name: str
    latest: str
    review_by: date
    reason: str


def _default_fetch_json(url: str) -> Any:
    request = Request(url, headers={"User-Agent": "firmware-agent-dep-check"})
    with urlopen(request, timeout=HTTP_TIMEOUT_SECONDS) as response:
        return json.loads(response.read().decode("utf-8"))


def _default_run_uv(command: list[str], cwd: Path) -> str:
    result = subprocess.run(
        command,
        cwd=cwd,
        capture_output=True,
        text=True,
        check=True,
        timeout=SUBPROCESS_TIMEOUT_SECONDS,
    )
    return result.stdout + result.stderr


def _default_list_remote_tags(url: str) -> list[str]:
    result = subprocess.run(
        ["git", "ls-remote", "--tags", url],
        capture_output=True,
        text=True,
        check=True,
        timeout=SUBPROCESS_TIMEOUT_SECONDS,
    )
    tags: list[str] = []
    for line in result.stdout.splitlines():
        ref = line.split("\t")[-1]
        if ref.endswith("^{}"):
            continue
        prefix = "refs/tags/"
        if ref.startswith(prefix):
            tags.append(ref[len(prefix) :])
    return tags


def normalize_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _dict(value: Any, message: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(message)
    return cast(dict[str, Any], value)


def project_data(repo_root: Path) -> dict[str, Any]:
    with (repo_root / "pyproject.toml").open("rb") as stream:
        payload: Any = tomllib.load(stream)
    return _dict(payload, "pyproject.toml is not an object")


def dependency_names(data: dict[str, Any]) -> list[str]:
    """Normalized dependency names from project.dependencies + dev group."""
    names: list[str] = []
    project = _dict(data.get("project"), "pyproject.toml has no [project]")

    def add(raw: Any) -> None:
        if not isinstance(raw, str):
            return
        match = re.match(r"^([A-Za-z0-9_.-]+)", raw.strip())
        if match is None:
            return
        name = normalize_name(match.group(1))
        if name not in names:
            names.append(name)

    for dep in project.get("dependencies", []):
        add(dep)
    groups = _dict(data.get("dependency-groups", {}), "dependency-groups is not an object")
    for deps in groups.values():
        if not isinstance(deps, list):
            continue
        for dep in cast(list[Any], deps):
            add(dep)
    return names


def _uv_source_names(data: dict[str, Any]) -> set[str]:
    """Deps sourced from git/URL (no PyPI comparison applies)."""
    sources = _dict(data.get("tool", {}).get("uv", {}).get("sources", {}), "tool.uv.sources")
    return {normalize_name(name) for name in sources}


def lock_versions(repo_root: Path) -> dict[str, str]:
    with (repo_root / "uv.lock").open("rb") as stream:
        payload: Any = tomllib.load(stream)
    lock_data = _dict(payload, "uv.lock is not an object")
    packages = lock_data.get("package")
    if not isinstance(packages, list):
        raise ValueError("uv.lock has no [[package]] entries")
    versions: dict[str, str] = {}
    for package in cast(list[Any], packages):
        package_data = _dict(package, "uv.lock contains a malformed package entry")
        name = package_data.get("name")
        version = package_data.get("version")
        if isinstance(name, str) and isinstance(version, str):
            versions[normalize_name(name)] = version
    return versions


def _pypi_latest(name: str, fetch_json: FetchJson) -> str:
    payload = _dict(
        fetch_json(f"https://pypi.org/pypi/{name}/json"),
        f"PyPI response is invalid for {name}",
    )
    info = _dict(payload.get("info"), f"PyPI response has no info for {name}")
    latest = info.get("version")
    if not isinstance(latest, str) or not latest:
        raise ValueError(f"PyPI response has no version for {name}")
    return latest


def check_pypi(
    repo_root: Path, *, fetch_json: FetchJson = _default_fetch_json
) -> list[DependencyStatus]:
    data = project_data(repo_root)
    source_names = _uv_source_names(data)
    versions = lock_versions(repo_root)
    statuses: list[DependencyStatus] = []
    for name in dependency_names(data):
        if name in source_names:
            continue
        current = versions.get(name)
        if current is None:
            raise ValueError(f"uv.lock has no resolved version for {name}")
        try:
            latest = _pypi_latest(name, fetch_json)
        except (ValueError, OSError):
            latest = "?"
        statuses.append(
            DependencyStatus(
                "pypi",
                name,
                current,
                latest,
                "pyproject.toml",
                latest not in ("?", current),
                "" if latest != "?" else "fetch failed",
                fetch_failed=latest == "?",
            )
        )
    return statuses


_YANKED_RE = re.compile(
    r"([A-Za-z0-9][A-Za-z0-9_.-]*)\s*"
    r"(?:==\s*([A-Za-z0-9_.+-]+)|([<>!=~]+[^\s,<>!=~)]+(?:,[<>!=~]+[^\s,<>!=~)]+)*))"
    r"\s+(?:was|were)\s+yanked"
)


def _yanked_lock_statuses(
    exc: BaseException,
    fetch_json: FetchJson,
) -> list[DependencyStatus]:
    """Return outdated rows when `uv lock --upgrade` fails due to a yanked package."""
    text = "\n".join(
        part
        for part in (
            str(exc),
            str(getattr(exc, "stdout", "") or ""),
            str(getattr(exc, "stderr", "") or ""),
        )
        if part
    )
    seen: set[tuple[str, str]] = set()
    statuses: list[DependencyStatus] = []
    for match in _YANKED_RE.finditer(text):
        pkg = match.group(1)
        yanked_ver = (match.group(2) or match.group(3) or "").strip()
        key = (pkg.lower(), yanked_ver)
        if key in seen:
            continue
        seen.add(key)
        latest = "?"
        try:
            payload: Any = fetch_json(f"https://pypi.org/pypi/{pkg}/json")
            info: Any = payload["info"]
            candidate: Any = info["version"]
            is_yanked = bool(info.get("yanked"))
            if (
                isinstance(candidate, str)
                and candidate
                and not is_yanked
                and candidate != yanked_ver
            ):
                latest = candidate
        except Exception:
            latest = "?"
        has_replacement = latest != "?"
        note = (
            "yanked on PyPI (uv lock); check constraints to unblock"
            if has_replacement
            else "yanked on PyPI (uv lock); no non-yanked release found"
        )
        statuses.append(
            DependencyStatus(
                "pypi-lock",
                pkg,
                yanked_ver,
                latest,
                "uv.lock",
                has_replacement,
                note,
                fetch_failed=not has_replacement,
            )
        )
    return statuses


def check_pypi_lock(
    repo_root: Path,
    direct_names: set[str],
    *,
    run_uv: RunUv = _default_run_uv,
    fetch_json: FetchJson = _default_fetch_json,
) -> list[DependencyStatus]:
    """Transitive drift per `uv lock --upgrade --dry-run` (Update/Add/Remove lines)."""
    try:
        output = run_uv(["uv", "lock", "--upgrade", "--dry-run"], repo_root)
    except (RuntimeError, subprocess.CalledProcessError) as exc:
        yanked = _yanked_lock_statuses(exc, fetch_json)
        if yanked:
            return yanked
        raise
    patterns = (
        (re.compile(r"^Update (\S+) v(\S+) -> v(\S+)$"), "update"),
        (re.compile(r"^Add (\S+) v(\S+)$"), "add"),
        (re.compile(r"^Remove (\S+) v(\S+)$"), "remove"),
    )
    statuses: list[DependencyStatus] = []
    for line in output.splitlines():
        line = line.strip()
        for pattern, kind in patterns:
            match = pattern.fullmatch(line)
            if match is None:
                continue
            groups = match.groups()
            name = groups[0]
            if normalize_name(name) in direct_names:
                break
            if kind == "update":
                current, latest, note = groups[1], groups[2], ""
            elif kind == "add":
                current, latest, note = "-", groups[1], "would be added"
            else:
                current, latest, note = groups[1], "-", "would be removed"
            statuses.append(
                DependencyStatus("pypi-lock", name, current, latest, "uv.lock", True, note)
            )
            break
    return statuses


def uv_version_pin(repo_root: Path) -> str | None:
    data = project_data(repo_root)
    return data.get("tool", {}).get("uv", {}).get("required-version")


def check_uv_pin(
    repo_root: Path, *, fetch_json: FetchJson = _default_fetch_json
) -> list[DependencyStatus]:
    current = (uv_version_pin(repo_root) or "").removeprefix("==")
    try:
        latest = _pypi_latest("uv", fetch_json)
    except (ValueError, OSError):
        latest = "?"
    outdated = latest != "?" and bool(current) and latest != current
    return [
        DependencyStatus(
            "uv-pin",
            "uv",
            current or "-",
            latest,
            "pyproject.toml [tool.uv] required-version",
            outdated,
            "" if latest != "?" else "fetch failed",
            fetch_failed=latest == "?",
        )
    ]


def workflow_files(repo_root: Path) -> list[Path]:
    directory = repo_root / ".github" / "workflows"
    return sorted(directory.glob("*.yml")) + sorted(directory.glob("*.yaml"))


# Action paths may carry subdirectories (owner/repo/sub/path@sha); the
# remote version lookup only ever needs the first two segments.
_ACTION = re.compile(r"uses:\s*([\w.-]+/[\w.-]+(?:/[\w.-]+)*)@([0-9a-f]{40})(?:\s*#\s*(v[\w.-]+))?")
_UVX = re.compile(r"uvx\s+([\w.-]+)@([\w.]+)")


def _action_repo(uses_path: str) -> str:
    return "/".join(uses_path.split("/")[:2])


def _github_latest_tag(repo: str, list_remote_tags: ListRemoteTags, prefix: str = "") -> str:
    try:
        tags = list_remote_tags(f"https://github.com/{repo}")
    except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return ""
    # The strip prefix is optional upstream-side: e.g. mermaid-cli tags are
    # bare "9.4.0" while SEMERU tags carry their "jdk-" prefix.
    pattern = r"(?:" + re.escape(prefix) + r")?v?\d+(?:\.\d+){2,}"
    versioned = sorted(
        (t for t in tags if re.fullmatch(pattern, t)),
        key=lambda t: tuple(int(p) for p in t.removeprefix(prefix).removeprefix("v").split(".")),
    )
    return versioned[-1] if versioned else ""


def check_github_actions(
    repo_root: Path, *, list_remote_tags: ListRemoteTags = _default_list_remote_tags
) -> list[DependencyStatus]:
    statuses: list[DependencyStatus] = []
    uvx_statuses: list[DependencyStatus] = []
    seen: set[str] = set()
    seen_uvx: set[tuple[str, str]] = set()
    for workflow in workflow_files(repo_root):
        text = workflow.read_text(encoding="utf-8")
        for uses_path, _sha, comment in _ACTION.findall(text):
            repo = _action_repo(uses_path)
            if repo in seen:
                continue
            seen.add(repo)
            latest = _github_latest_tag(repo, list_remote_tags)
            outdated = bool(comment and latest) and latest != comment
            note = "" if latest else "fetch failed"
            if not comment:
                note = f"{note}; no version comment".strip("; ")
            statuses.append(
                DependencyStatus(
                    "github-actions",
                    repo,
                    comment or "sha-pinned",
                    latest or "?",
                    ".github/workflows",
                    outdated,
                    note,
                    fetch_failed=not latest,
                )
            )
        for tool, pin in _UVX.findall(text):
            # A tool pinned on several lines (e.g. a SARIF run plus a gate
            # run) must not render one report row per matching line.
            if (tool, pin) in seen_uvx:
                continue
            seen_uvx.add((tool, pin))
            try:
                latest = _pypi_latest(tool, _default_fetch_json)
            except (ValueError, OSError):
                latest = "?"
            uvx_statuses.append(
                DependencyStatus(
                    "pypi-uvx",
                    tool,
                    pin,
                    latest,
                    ".github/workflows",
                    bool(latest != "?") and latest != pin,
                    "" if latest != "?" else "fetch failed",
                    fetch_failed=latest == "?",
                )
            )
    return statuses + uvx_statuses


# Workflow steps also pin tools by downloading them directly: wheel files
# from files.pythonhosted.org, release tarballs from github.com
# releases/download URLs, and trivy binaries via the `version:` input of
# aquasecurity actions. These pins sit outside `uses:`/`uvx` and need
# their own tracking.
_GH_DOWNLOAD = re.compile(r"github\.com/([\w.-]+/[\w.-]+)/releases/download/(v[\w.-]+)/")
_WHEEL = re.compile(r"\b([A-Za-z0-9][\w.]*?)-(\d+\.\d+\.\d+)-py3[^\s'\"]*\.whl")
_TRIVY_USES = re.compile(r"uses:\s*aquasecurity/(?:trivy-action|setup-trivy)@[0-9a-f]{40}")
_TRIVY_VERSION = re.compile(r"^\s*version:\s*[\"']?v?(\d+\.\d+\.\d+)", re.M)
_STEP_START = re.compile(r"^\s*- (?:name|uses|run):", re.M)


def _trivy_pins(text: str) -> list[str]:
    """`version:` inputs inside each aquasecurity trivy step's `with:` block."""
    pins: list[str] = []
    for match in _TRIVY_USES.finditer(text):
        boundary = _STEP_START.search(text, match.end())
        window = text[match.end() : boundary.start() if boundary else None]
        version = _TRIVY_VERSION.search(window)
        if version is not None:
            pins.append(version.group(1))
    return pins


def check_workflow_downloads(
    repo_root: Path,
    *,
    fetch_json: FetchJson = _default_fetch_json,
    list_remote_tags: ListRemoteTags = _default_list_remote_tags,
) -> list[DependencyStatus]:
    statuses: list[DependencyStatus] = []
    seen: set[tuple[str, str]] = set()

    def add(name: str, current: str, latest: str, source: str, outdated: bool) -> None:
        if (name, current) in seen:
            return
        seen.add((name, current))
        statuses.append(
            DependencyStatus(
                "direct-download",
                name,
                current,
                latest or "?",
                source,
                outdated,
                "" if latest else "fetch failed",
                fetch_failed=not latest,
            )
        )

    for workflow in workflow_files(repo_root):
        text = workflow.read_text(encoding="utf-8")
        source = f".github/workflows/{workflow.name}"
        for name, version in _WHEEL.findall(text):
            try:
                latest = _pypi_latest(name, fetch_json)
            except (ValueError, OSError):
                latest = ""
            add(
                normalize_name(name),
                version,
                latest,
                source,
                bool(latest) and latest != version,
            )
        for repo, tag in _GH_DOWNLOAD.findall(text):
            latest = _github_latest_tag(repo, list_remote_tags)
            add(repo, tag, latest, source, bool(latest) and latest != tag)
        for version in _trivy_pins(text):
            latest = _github_latest_tag("aquasecurity/trivy", list_remote_tags)
            add(
                "aquasecurity/trivy",
                version,
                latest,
                source,
                bool(latest) and latest.lstrip("v") != version.lstrip("v"),
            )
    return statuses


_GIT_CLONE = re.compile(
    r"git\s+clone[\s\S]{0,200}?--branch\s+(\S+)\s*(?:\\\s*\n\s*)?"
    r"\s*(https://github\.com/([\w.-]+/[\w.-]+))"
)


def check_git_clones(
    repo_root: Path, *, list_remote_tags: ListRemoteTags = _default_list_remote_tags
) -> list[DependencyStatus]:
    """`git clone --branch <ref> <github-url>` pins inside workflows
    (e.g. the pinned Lynis checkout in container-audit.yml)."""
    statuses: list[DependencyStatus] = []
    seen: set[tuple[str, str]] = set()
    for workflow in workflow_files(repo_root):
        for ref, _url, repo in _GIT_CLONE.findall(workflow.read_text(encoding="utf-8")):
            if (repo, ref) in seen:
                continue
            seen.add((repo, ref))
            latest = _github_latest_tag(repo, list_remote_tags)
            outdated = bool(latest) and latest != ref
            statuses.append(
                DependencyStatus(
                    "git-clone",
                    repo,
                    ref,
                    latest or "?",
                    workflow.name,
                    outdated,
                    "" if latest else "fetch failed",
                    fetch_failed=not latest,
                )
            )
    return statuses


_DOCKER_ARG = re.compile(r"^ARG\s+([A-Z][A-Z0-9_]*)=([^\s#]+)", re.MULTILINE)
_DOCKER_FROM = re.compile(r"^FROM\s+([^\s:@]+)(?::([^\s@]+))?", re.MULTILINE)
_DOCKERFILES = ["firmware-tools.Dockerfile"]
_MRUBY_MANIFEST = "docker/third_party.manifest"
_MRUBY_RELEASE_URL = re.compile(
    r"\|https://github\.com/mruby/mruby/releases/download/([\d.]+)/mruby-\1\.tar\.gz\|"
)


def check_mruby_manifest(repo_root: Path, list_remote_tags: ListRemoteTags) -> DependencyStatus:
    manifest = repo_root / _MRUBY_MANIFEST
    match = (
        _MRUBY_RELEASE_URL.search(manifest.read_text(encoding="utf-8"))
        if manifest.is_file()
        else None
    )
    if match is None:
        return DependencyStatus(
            "manifest", "mruby", "-", "?", _MRUBY_MANIFEST, False, "pin missing"
        )
    current = match[1]
    latest = _github_latest_tag("mruby/mruby", list_remote_tags)
    return DependencyStatus(
        "manifest",
        "mruby",
        current,
        latest or "?",
        _MRUBY_MANIFEST,
        bool(latest) and latest != current,
        "" if latest else "fetch failed",
        fetch_failed=not latest,
    )


def docker_arg_pins(repo_root: Path) -> dict[str, str]:
    """ARG name -> default value across docker/*.Dockerfile."""
    values: dict[str, str] = {}
    for name in _DOCKERFILES:
        path = repo_root / "docker" / name
        if not path.is_file():
            continue
        for key, value in _DOCKER_ARG.findall(path.read_text(encoding="utf-8")):
            values[key] = value
    return values


def docker_base_image(repo_root: Path) -> tuple[str, str] | None:
    """First non-ARG FROM image: (image, tag) of the runtime base stage."""
    for name in _DOCKERFILES:
        path = repo_root / "docker" / name
        if not path.is_file():
            continue
        for image, tag in _DOCKER_FROM.findall(path.read_text(encoding="utf-8")):
            if "$" in image or "$" in tag or tag == "":
                continue
            if image == "ghcr.io/astral-sh/uv":
                continue  # tracked via the UV_VERSION docker-arg
            return image, tag
    return None


_DOCKER_ARG_UPSTREAMS = {
    # ARG name -> (github repo, current-tag prefix stripped before compare)
    "UV_VERSION": ("astral-sh/uv", ""),
}


def check_docker_args(
    repo_root: Path,
    *,
    list_remote_tags: ListRemoteTags = _default_list_remote_tags,
    fetch_json: FetchJson = _default_fetch_json,
) -> list[DependencyStatus]:
    statuses: list[DependencyStatus] = []
    values = docker_arg_pins(repo_root)
    for arg, (repo, strip) in _DOCKER_ARG_UPSTREAMS.items():
        current = values.get(arg)
        if current is None:
            statuses.append(
                DependencyStatus("docker-arg", arg, "-", "?", _DOCKERFILES[0], False, "ARG missing")
            )
            continue
        upstream_repo = repo.format(major=current.split(".")[0])
        latest = _github_latest_tag(upstream_repo, list_remote_tags, prefix=strip)
        latest_cmp = latest.removeprefix(strip)
        current_cmp = current.removeprefix(strip)
        outdated = bool(latest_cmp) and latest_cmp != current_cmp
        statuses.append(
            DependencyStatus(
                "docker-arg",
                arg,
                current,
                latest or "?",
                _DOCKERFILES[0],
                outdated,
                "" if latest_cmp else "fetch failed",
                fetch_failed=not latest_cmp,
            )
        )
    current = values.get("PLATFORMIO_VERSION")
    if current is None:
        statuses.append(
            DependencyStatus(
                "docker-arg",
                "PLATFORMIO_VERSION",
                "-",
                "?",
                _DOCKERFILES[0],
                False,
                "ARG missing",
            )
        )
    else:
        try:
            latest = _pypi_latest("platformio", fetch_json)
        except (OSError, ValueError):
            latest = ""
        statuses.append(
            DependencyStatus(
                "docker-arg",
                "PLATFORMIO_VERSION",
                current,
                latest or "?",
                _DOCKERFILES[0],
                bool(latest) and latest != current,
                "" if latest else "fetch failed",
                fetch_failed=not latest,
            )
        )
    # Espressif QEMU releases tag as esp-develop-X.Y.Z-YYYYMMDD; the
    # zero-padded date suffix sorts correctly as a plain string.
    current = values.get("ESP_QEMU_RELEASE")
    if current is None:
        statuses.append(
            DependencyStatus(
                "docker-arg", "ESP_QEMU_RELEASE", "-", "?", _DOCKERFILES[0], False, "ARG missing"
            )
        )
    else:
        try:
            esp_tags = list_remote_tags("https://github.com/espressif/qemu")
        except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
            esp_tags = []
        versioned = sorted(
            t for t in esp_tags if re.fullmatch(r"esp-develop-\d+\.\d+\.\d+-\d{8}", t)
        )
        latest = versioned[-1] if versioned else ""
        statuses.append(
            DependencyStatus(
                "docker-arg",
                "ESP_QEMU_RELEASE",
                current,
                latest or "?",
                _DOCKERFILES[0],
                bool(latest) and latest != current,
                "" if latest else "fetch failed",
                fetch_failed=not latest,
            )
        )
    # SDCC releases live on SourceForge, not GitHub: best_release.json names
    # the newest installer asset, whose directory embeds the version
    # (/sdcc-win64/4.6.0/sdcc-4.6.0-x64-setup.exe).
    current = values.get("SDCC_VERSION")
    if current is None:
        statuses.append(
            DependencyStatus(
                "docker-arg", "SDCC_VERSION", "-", "?", _DOCKERFILES[0], False, "ARG missing"
            )
        )
    else:
        latest = ""
        try:
            payload = _dict(
                fetch_json("https://sourceforge.net/projects/sdcc/best_release.json"),
                "sourceforge best_release response is invalid for sdcc",
            )
            release = _dict(
                payload.get("release"), "sourceforge best_release has no release object"
            )
            filename = release.get("filename")
            match = re.search(r"/(\d+\.\d+\.\d+)/", filename) if isinstance(filename, str) else None
            latest = match.group(1) if match else ""
        except (OSError, ValueError):
            latest = ""
        statuses.append(
            DependencyStatus(
                "docker-arg",
                "SDCC_VERSION",
                current,
                latest or "?",
                _DOCKERFILES[0],
                bool(latest) and latest != current,
                "" if latest else "fetch failed",
                fetch_failed=not latest,
            )
        )
    # The PlatformIO registry pin `espressif32@X.Y.Z` tracks
    # platformio/platform-espressif32 releases (vX.Y.Z tags).
    current = values.get("ESPRESSIF32_PLATFORM")
    if current is None:
        statuses.append(
            DependencyStatus(
                "docker-arg",
                "ESPRESSIF32_PLATFORM",
                "-",
                "?",
                _DOCKERFILES[0],
                False,
                "ARG missing",
            )
        )
    else:
        latest_tag = _github_latest_tag("platformio/platform-espressif32", list_remote_tags)
        latest = latest_tag.lstrip("v")
        statuses.append(
            DependencyStatus(
                "docker-arg",
                "ESPRESSIF32_PLATFORM",
                current,
                f"espressif32@{latest}" if latest else "?",
                _DOCKERFILES[0],
                bool(latest) and current != f"espressif32@{latest}",
                "" if latest else "fetch failed",
                fetch_failed=not latest,
            )
        )
    return statuses


_DOCKER_DEB_UPSTREAMS = {
    # ARG name -> Debian source package tracked in unstable (sid). The
    # Dockerfile pins snapshot.debian.org .debs instead of the resolute apt
    # versions, so sid is the upstream of record for the pins.
    "CPPCHECK_VERSION": "cppcheck",
    "PCRE2_VERSION": "pcre2",
}


def _debian_sid_latest(source: str, fetch_json: FetchJson) -> str:
    payload = _dict(
        fetch_json(f"https://sources.debian.org/api/src/{source}/"),
        f"sources.debian.org response is invalid for {source}",
    )
    versions = payload.get("versions")
    if not isinstance(versions, list):
        raise ValueError(f"sources.debian.org response has no versions for {source}")
    for entry in cast(list[Any], versions):
        if not isinstance(entry, dict):
            continue
        entry_map = _dict(entry, f"sources.debian.org version entry is not an object for {source}")
        suites = entry_map.get("suites")
        version = entry_map.get("version")
        if isinstance(suites, list) and "sid" in suites and isinstance(version, str):
            return version
    return ""


def check_docker_debs(
    repo_root: Path, *, fetch_json: FetchJson = _default_fetch_json
) -> list[DependencyStatus]:
    statuses: list[DependencyStatus] = []
    values = docker_arg_pins(repo_root)
    for arg, source in _DOCKER_DEB_UPSTREAMS.items():
        current = values.get(arg)
        if current is None:
            statuses.append(
                DependencyStatus("docker-deb", arg, "-", "?", _DOCKERFILES[0], False, "ARG missing")
            )
            continue
        try:
            latest = _debian_sid_latest(source, fetch_json)
        except (OSError, ValueError):
            latest = ""
        statuses.append(
            DependencyStatus(
                "docker-deb",
                arg,
                current,
                latest or "?",
                _DOCKERFILES[0],
                bool(latest) and latest != current,
                "" if latest else "fetch failed",
                fetch_failed=not latest,
            )
        )
    return statuses


_DOCKERHUB_TAGS = (
    "https://hub.docker.com/v2/repositories/library/{image}/tags"
    "?page_size=100&name={name}&ordering=last_updated"
)


def _docker_tag_names(fetch_json: FetchJson, image: str, name: str = "") -> list[str]:
    url: str | None = _DOCKERHUB_TAGS.format(image=image, name=name)
    tags: list[str] = []
    for _page in range(10):
        if url is None:
            break
        try:
            data = fetch_json(url)
        except (ValueError, OSError):
            return []
        for item in data.get("results", []):
            tag_name = item.get("name")
            if isinstance(tag_name, str):
                tags.append(tag_name)
        next_url = data.get("next")
        url = next_url if isinstance(next_url, str) and next_url else None
    return tags


def _supported_docker_base(image: str, tag: str) -> bool:
    return (image == "ubuntu" and re.fullmatch(r"\d{2}\.\d{2}", tag) is not None) or (
        image == "debian" and re.fullmatch(r"\d+-slim", tag) is not None
    )


def _latest_docker_base_tag(fetch_json: FetchJson, image: str, current: str) -> str | None:
    if image == "ubuntu":
        tags = [
            t
            for t in _docker_tag_names(fetch_json, image)
            if re.fullmatch(r"\d{2}\.\d{2}", t) and t.endswith(".04")
        ]
        return max(
            tags,
            key=lambda t: tuple(int(p) for p in t.split(".")),
            default=None,
        )
    if image == "debian":
        tags = [
            t
            for t in _docker_tag_names(fetch_json, image, name="-slim")
            if re.fullmatch(r"\d+-slim", t)
        ]
        return max(tags, key=lambda t: int(t.removesuffix("-slim")), default=None)
    return None


def check_docker_base(
    repo_root: Path, *, fetch_json: FetchJson = _default_fetch_json
) -> list[DependencyStatus]:
    base = docker_base_image(repo_root)
    if base is None:
        return []
    image, current = base
    if not _supported_docker_base(image, current):
        return [
            DependencyStatus(
                "docker-base", image, current, "?", _DOCKERFILES[0], False, "unhandled image"
            )
        ]
    latest = _latest_docker_base_tag(fetch_json, image, current)
    outdated = latest is not None and latest != current
    return [
        DependencyStatus(
            "docker-base",
            image,
            current,
            latest or "?",
            _DOCKERFILES[0],
            outdated,
            "" if latest else "fetch failed",
            fetch_failed=latest is None,
        )
    ]


_PYTHON_TAG_RE = re.compile(r"v(\d+)\.(\d+)\.\d+")


def _python_minor(value: str, source: str) -> tuple[int, int]:
    match = re.search(r"(\d+)\.(\d+)", value)
    if match is None:
        raise ValueError(f"unparseable python version {value!r} in {source}")
    return int(match.group(1)), int(match.group(2))


def check_python_versions(
    repo_root: Path, *, list_remote_tags: ListRemoteTags = _default_list_remote_tags
) -> list[DependencyStatus]:
    """Compare the repo's Python minor pins against the latest stable CPython minor."""
    values: list[tuple[str, str]] = []
    data = project_data(repo_root)
    requires_python = data.get("project", {}).get("requires-python")
    if not isinstance(requires_python, str):
        raise ValueError("pyproject.toml has no requires-python")
    requires_match = re.search(r"(\d+)\.(\d+)", requires_python)
    if requires_match is None:
        raise ValueError(f"invalid requires-python: {requires_python}")
    values.append((f"{requires_match.group(1)}.{requires_match.group(2)}", "pyproject.toml"))
    args = docker_arg_pins(repo_root)
    if "PYTHON_VERSION" in args:
        values.append((args["PYTHON_VERSION"], _DOCKERFILES[0]))
    for dockerfile in _DOCKERFILES:
        path = repo_root / "docker" / dockerfile
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        for minor in re.findall(r"uv\s+python\s+install\s+(\d+\.\d+)", text):
            values.append((minor, dockerfile))
        for minor in re.findall(r"uv\s+venv\s+--python\s+(\d+\.\d+)", text):
            values.append((minor, dockerfile))
        for minor in re.findall(r"python3\.(\d+)", text):
            values.append((f"3.{minor}", dockerfile))
    dotfile = repo_root / ".python-version"
    if dotfile.is_file():
        match = re.search(r"(\d+\.\d+)", dotfile.read_text(encoding="utf-8"))
        if match is not None:
            values.append((match.group(1), ".python-version"))
    for workflow in workflow_files(repo_root):
        text = workflow.read_text(encoding="utf-8")
        minors = {f"3.{minor}" for minor in re.findall(r'"3\.(\d+)"', text)}
        minors.update(re.findall(r"python-version:\s*(\d+\.\d+)", text))
        for minor in sorted(minors):
            values.append((minor, workflow.name))
    tags = list_remote_tags("https://github.com/python/cpython")
    stable_minors = sorted(
        {
            (int(match.group(1)), int(match.group(2)))
            for tag in tags
            if (match := _PYTHON_TAG_RE.fullmatch(tag))
        }
    )
    if not stable_minors:
        raise ValueError("no stable CPython minor series found")
    latest_minor = stable_minors[-1]
    latest = ".".join(str(part) for part in latest_minor)
    # A source that already pins the latest minor (a CI matrix spanning
    # 3.12-3.15 alongside it) needs no update for its older legs.
    sources_at_latest = {
        source for value, source in values if _python_minor(value, source) >= latest_minor
    }
    statuses: list[DependencyStatus] = []
    seen: set[tuple[str, str]] = set()
    for value, source in values:
        key = (value, source)
        if key in seen:
            continue
        seen.add(key)
        current_minor = _python_minor(value, source)
        statuses.append(
            DependencyStatus(
                "python-version",
                f"Python version ({source})",
                value,
                latest,
                source,
                current_minor < latest_minor and source not in sources_at_latest,
            )
        )
    return statuses


def load_deferrals(repo_root: Path) -> list[DependencyDeferral]:
    path = repo_root / "scripts" / "dependency_update_deferrals.json"
    if not path.is_file():
        return []
    with path.open(encoding="utf-8") as stream:
        payload: Any = json.load(stream)
    root = _dict(payload, "dependency deferrals must be an object")
    if set(root) != {"deferrals"}:
        raise ValueError("dependency deferrals have unknown top-level keys")
    raw_deferrals = root.get("deferrals")
    if not isinstance(raw_deferrals, list):
        raise ValueError("dependency deferrals must be an array")
    deferrals: list[DependencyDeferral] = []
    required_keys = {"surface", "name", "latest", "review_by", "reason"}
    for raw_deferral in cast(list[Any], raw_deferrals):
        data = _dict(raw_deferral, "dependency deferral is not an object")
        if set(data) != required_keys:
            raise ValueError("dependency deferral has unknown or missing keys")
        surface = data["surface"]
        name = data["name"]
        latest = data["latest"]
        review_by = data["review_by"]
        reason = data["reason"]
        if (
            not isinstance(surface, str)
            or surface not in DEPENDENCY_SURFACES
            or not isinstance(name, str)
            or not name
            or not isinstance(latest, str)
            or not latest
            or not isinstance(review_by, str)
            or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", review_by)
            or not isinstance(reason, str)
            or not reason
        ):
            raise ValueError("dependency deferral has an invalid field")
        try:
            review_date = date.fromisoformat(review_by)
        except ValueError as exc:
            raise ValueError(f"dependency deferral has invalid review_by: {review_by}") from exc
        deferrals.append(DependencyDeferral(surface, name, latest, review_date, reason))
    return deferrals


def apply_deferrals(
    statuses: list[DependencyStatus],
    deferrals: list[DependencyDeferral],
    today: date,
) -> list[DependencyStatus]:
    applied: list[DependencyStatus] = []
    for status in statuses:
        replacement = status
        if status.outdated:
            for deferral in deferrals:
                if (
                    deferral.surface == status.surface
                    and deferral.name in ("*", status.name)
                    and deferral.latest == status.latest
                    and deferral.review_by >= today
                ):
                    note = f"deferred until {deferral.review_by.isoformat()}: {deferral.reason}"
                    if status.note:
                        note = f"{status.note}; {note}"
                    replacement = replace(status, outdated=False, note=note, deferred=True)
                    break
        applied.append(replacement)
    return applied


def _default_fetch_bytes(url: str) -> bytes:
    request = Request(url, headers={"User-Agent": "vibebb-dependency-check"})
    with urlopen(request, timeout=HTTP_TIMEOUT_SECONDS) as response:
        return response.read()


_NPM_LATEST_URL = "https://registry.npmjs.org/npm/latest"
_UNDICI_PACKUMENT_URL = "https://registry.npmjs.org/undici"
_UNDICI_ARG = re.compile(r"^ARG\s+UNDICI_VERSION=(\S+)", re.M)
_CROSS_SPAWN_ARG = re.compile(r"^ARG\s+CROSS_SPAWN_VERSION=(\S+)", re.M)
_TAR_ARG = re.compile(r"^ARG\s+TAR_VERSION=(\S+)", re.M)
_HTTP_CACHE_SEMANTICS_ARG = re.compile(r"^ARG\s+HTTP_CACHE_SEMANTICS_VERSION=(\S+)", re.M)
_WS_ARG = re.compile(r"^ARG\s+WS_VERSION=(\S+)", re.M)
_VITE_ARG = re.compile(r"^ARG\s+VITE_VERSION=(\S+)", re.M)
_ROLLDOWN_ARG = re.compile(r"^ARG\s+ROLLDOWN_VERSION=(\S+)", re.M)
_ROLLDOWN_BINDING_ARG = re.compile(r"^ARG\s+ROLLDOWN_VERSION=(\S+)", re.M)


def _dict_get(payload: object, key: str) -> Any:
    if not isinstance(payload, dict):
        return None
    return cast("dict[str, Any]", payload).get(key)


def _bundled_undici_version(tarball: bytes) -> str:
    """undici version vendored inside an npm release tarball."""
    with tarfile.open(fileobj=io.BytesIO(tarball), mode="r:gz") as archive:
        member = archive.extractfile("package/node_modules/undici/package.json")
        if member is None:
            raise ValueError("npm tarball has no bundled undici/package.json")
        data = json.loads(member.read().decode("utf-8"))
    version = data.get("version")
    if not isinstance(version, str) or not version:
        raise ValueError("bundled undici package.json has no version")
    return version


def _latest_in_major(packument: dict[str, Any], major: str) -> str:
    versions: list[str] = [
        v
        for v in packument.get("versions", {})
        if isinstance(v, str)
        and v.startswith(f"{major}.")
        and all(part.isdigit() for part in v.split("."))
    ]
    versions.sort(key=lambda v: [int(p) for p in v.split(".")])
    return versions[-1] if versions else ""


def check_bundled_undici(
    repo_root: Path,
    *,
    fetch_json: FetchJson = _default_fetch_json,
    fetch_bytes: Callable[[str], bytes] = _default_fetch_bytes,
) -> list[DependencyStatus]:
    """npm's vendored undici vs. the Dockerfile's UNDICI_VERSION swap pin.

    The tools image swaps npm's bundled undici tarball for a fixed release
    (UNDICI_VERSION + UNDICI_SHA256). When upstream npm vendors a version
    >= the pin, the swap is removable.
    """
    statuses: list[DependencyStatus] = []
    source = "docker/"
    pin = ""
    for dockerfile in sorted((repo_root / "docker").glob("*.Dockerfile")):
        match = _UNDICI_ARG.search(dockerfile.read_text(encoding="utf-8"))
        if match is not None:
            pin = match.group(1)
            source = str(dockerfile.relative_to(repo_root))
            break
    if not pin:
        return statuses

    bundled = ""
    npm_version = ""
    try:
        latest_npm = fetch_json(_NPM_LATEST_URL)
        npm_version = str(_dict_get(latest_npm, "version"))
        tarball = fetch_bytes(f"https://registry.npmjs.org/npm/-/npm-{npm_version}.tgz")
        bundled = _bundled_undici_version(tarball)
    except (OSError, ValueError, KeyError, tarfile.TarError):
        bundled = ""
    removable = bool(bundled) and _pkg_version_tuple(bundled) >= _pkg_version_tuple(pin)
    statuses.append(
        DependencyStatus(
            "bundled",
            "npm-bundled-undici",
            pin,
            f"{bundled} (npm {npm_version})" if bundled else "?",
            source,
            removable,
            (
                "npm now vendors a fixed undici - the UNDICI_VERSION tarball "
                "swap is removable (drop the swap and UNDICI_SHA256)"
                if removable
                else "swap still required while npm vendors an older undici"
                if bundled
                else "fetch failed"
            ),
            fetch_failed=not bundled,
        )
    )

    latest = ""
    try:
        packument = fetch_json(_UNDICI_PACKUMENT_URL)
        latest = _latest_in_major(packument, pin.split(".")[0])
    except (OSError, ValueError, AttributeError):
        latest = ""
    statuses.append(
        DependencyStatus(
            "bundled",
            "undici",
            pin,
            latest or "?",
            "npmjs.com",
            bool(latest) and latest != pin,
            ("" if latest else "fetch failed"),
            fetch_failed=not latest,
        )
    )
    return statuses


def check_bundled_cross_spawn(
    repo_root: Path,
    *,
    fetch_json: FetchJson = _default_fetch_json,
) -> list[DependencyStatus]:
    return _check_bundled_package(repo_root, "cross-spawn", _CROSS_SPAWN_ARG, fetch_json)


def check_bundled_tar(
    repo_root: Path,
    *,
    fetch_json: FetchJson = _default_fetch_json,
) -> list[DependencyStatus]:
    return _check_bundled_package(repo_root, "tar", _TAR_ARG, fetch_json)


def check_bundled_http_cache_semantics(
    repo_root: Path,
    *,
    fetch_json: FetchJson = _default_fetch_json,
) -> list[DependencyStatus]:
    return _check_bundled_package(
        repo_root,
        "http-cache-semantics",
        _HTTP_CACHE_SEMANTICS_ARG,
        fetch_json,
    )


def check_bundled_ws(
    repo_root: Path,
    *,
    fetch_json: FetchJson = _default_fetch_json,
) -> list[DependencyStatus]:
    return _check_bundled_package(repo_root, "ws", _WS_ARG, fetch_json)


def check_bundled_vite(
    repo_root: Path,
    *,
    fetch_json: FetchJson = _default_fetch_json,
) -> list[DependencyStatus]:
    return _check_bundled_package(repo_root, "vite", _VITE_ARG, fetch_json, patch_line=True)


def check_bundled_rolldown(
    repo_root: Path,
    *,
    fetch_json: FetchJson = _default_fetch_json,
) -> list[DependencyStatus]:
    return _check_bundled_package(repo_root, "rolldown", _ROLLDOWN_ARG, fetch_json, patch_line=True)


def check_bundled_rolldown_binding(
    repo_root: Path,
    *,
    fetch_json: FetchJson = _default_fetch_json,
) -> list[DependencyStatus]:
    return _check_bundled_package(
        repo_root,
        "@rolldown/binding-linux-x64-gnu",
        _ROLLDOWN_BINDING_ARG,
        fetch_json,
        patch_line=True,
    )


def _check_bundled_package(
    repo_root: Path,
    name: str,
    version_arg: re.Pattern[str],
    fetch_json: FetchJson,
    *,
    patch_line: bool = False,
) -> list[DependencyStatus]:
    source = "docker/"
    pin = ""
    for dockerfile in sorted((repo_root / "docker").glob("*.Dockerfile")):
        match = version_arg.search(dockerfile.read_text(encoding="utf-8"))
        if match is not None:
            pin = match.group(1)
            source = str(dockerfile.relative_to(repo_root))
            break
    if not pin:
        return []

    latest = ""
    try:
        packument = fetch_json(f"https://registry.npmjs.org/{name}")
        latest = (
            _latest_in_minor(packument, pin)
            if patch_line
            else _latest_in_major(packument, pin.split(".")[0])
        )
    except (OSError, ValueError, AttributeError):
        latest = ""
    return [
        DependencyStatus(
            "bundled",
            name,
            pin,
            latest or "?",
            source,
            bool(latest) and latest != pin,
            ("" if latest else "fetch failed"),
            fetch_failed=not latest,
        )
    ]


def _latest_in_minor(packument: dict[str, Any], version: str) -> str:
    parts = version.split(".")
    if len(parts) < 2:
        return ""
    prefix = ".".join(parts[:2]) + "."
    versions: list[str] = [
        v
        for v in packument.get("versions", {})
        if isinstance(v, str)
        and v.startswith(prefix)
        and all(part.isdigit() for part in v.split("."))
    ]
    versions.sort(key=lambda v: [int(p) for p in v.split(".")])
    return versions[-1] if versions else ""


def _pkg_version_tuple(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def check_dependency_updates(
    repo_root: Path,
    *,
    fetch_json: FetchJson = _default_fetch_json,
    list_remote_tags: ListRemoteTags = _default_list_remote_tags,
    run_uv: RunUv = _default_run_uv,
) -> list[DependencyStatus]:
    tag_cache: dict[str, list[str]] = {}

    def cached_tags(url: str) -> list[str]:
        if url not in tag_cache:
            tag_cache[url] = list_remote_tags(url)
        return tag_cache[url]

    pypi = check_pypi(repo_root, fetch_json=fetch_json)
    direct_names = {status.name for status in pypi}
    return [
        *pypi,
        *check_pypi_lock(repo_root, direct_names, run_uv=run_uv),
        *check_uv_pin(repo_root, fetch_json=fetch_json),
        *check_github_actions(repo_root, list_remote_tags=cached_tags),
        *check_workflow_downloads(repo_root, fetch_json=fetch_json, list_remote_tags=cached_tags),
        *check_docker_args(repo_root, list_remote_tags=cached_tags, fetch_json=fetch_json),
        check_mruby_manifest(repo_root, cached_tags),
        *check_docker_debs(repo_root, fetch_json=fetch_json),
        *check_git_clones(repo_root, list_remote_tags=cached_tags),
        *check_docker_base(repo_root, fetch_json=fetch_json),
        *check_python_versions(repo_root, list_remote_tags=cached_tags),
        *check_bundled_undici(repo_root, fetch_json=fetch_json),
        *check_bundled_cross_spawn(repo_root, fetch_json=fetch_json),
        *check_bundled_tar(repo_root, fetch_json=fetch_json),
        *check_bundled_http_cache_semantics(repo_root, fetch_json=fetch_json),
        *check_bundled_ws(repo_root, fetch_json=fetch_json),
        *check_bundled_vite(repo_root, fetch_json=fetch_json),
        *check_bundled_rolldown(repo_root, fetch_json=fetch_json),
        *check_bundled_rolldown_binding(repo_root, fetch_json=fetch_json),
    ]


def render_markdown(statuses: list[DependencyStatus]) -> str:
    labels = {
        "pypi": "PyPI (direct dependencies)",
        "pypi-lock": "PyPI (uv.lock transitive dependencies)",
        "uv-pin": "uv version pin",
        "python-version": "Python version",
        "github-actions": "GitHub Actions",
        "pypi-uvx": "PyPI (uvx tool pins in workflows)",
        "docker-arg": "Docker ARG",
        "docker-deb": "Docker .deb pins",
        "manifest": "Docker source manifest",
        "docker-base": "Docker base image",
        "git-clone": "Workflow git clones",
        "direct-download": "Direct downloads (workflow-pinned artifacts)",
        "bundled": "Bundled payloads (vendored in upstream artifacts)",
    }
    lines = ["# Dependency update check report", ""]
    for surface, label in labels.items():
        surface_statuses = [status for status in statuses if status.surface == surface]
        lines.extend([f"## {label}", ""])
        if surface == "pypi-lock":
            lines.append(
                "Transitive dependencies show only drifted entries "
                "(based on `uv lock --upgrade --dry-run` output)"
            )
            lines.append("")
        if not surface_statuses:
            lines.extend(["Nothing to check", ""])
            continue
        lines.extend(
            [
                "| dependency | current | latest | state | reference |",
                "| --- | --- | --- | --- | --- |",
            ]
        )
        ordered_statuses = [
            status
            for state in ("outdated", "deferred", "unknown", "current")
            for status in surface_statuses
            if (
                (state == "outdated" and status.outdated)
                or (state == "deferred" and status.deferred)
                or (
                    state == "unknown"
                    and status.fetch_failed
                    and not status.outdated
                    and not status.deferred
                )
                or (
                    state == "current"
                    and not status.outdated
                    and not status.deferred
                    and not status.fetch_failed
                )
            )
        ]
        for status in ordered_statuses:
            latest = status.latest
            if status.note:
                latest = f"{latest} ({status.note})"
            if status.outdated:
                state = "update available"
            elif status.deferred:
                state = "deferred"
            elif status.fetch_failed:
                state = "unknown"
            else:
                state = "up to date"
            lines.append(
                f"| {status.name} | {status.current} | {latest} | {state} | {status.source} |"
            )
        lines.append("")
    outdated_count = sum(status.outdated for status in statuses)
    deferred_count = sum(status.deferred for status in statuses)
    if deferred_count:
        lines.append(
            "deferred: "
            f"{deferred_count} (scripts/dependency_update_deferrals.json; "
            "re-listed when deadlines pass)"
        )
    lines.append(
        f"update candidates: {outdated_count}" if outdated_count else "No update candidates."
    )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--markdown", type=Path)
    parser.add_argument("--json", dest="json_path", type=Path)
    args = parser.parse_args(argv)
    try:
        repo_root = args.repo_root.resolve()
        statuses = check_dependency_updates(repo_root)
        statuses = apply_deferrals(statuses, load_deferrals(repo_root), date.today())
        markdown = render_markdown(statuses)
        if args.markdown is not None:
            args.markdown.write_text(markdown, encoding="utf-8")
        if args.json_path is not None:
            payload = {
                "statuses": [asdict(status) for status in statuses],
                "outdated_count": sum(status.outdated for status in statuses),
                "deferred_count": sum(status.deferred for status in statuses),
                "unknown_count": sum(status.fetch_failed for status in statuses),
            }
            args.json_path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
        print(markdown, end="")
        return 0
    except (
        OSError,
        ValueError,
        subprocess.CalledProcessError,
        subprocess.TimeoutExpired,
        tomllib.TOMLDecodeError,
    ) as exc:
        print(f"dependency update check failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
