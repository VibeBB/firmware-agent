from __future__ import annotations

import json
import subprocess
from datetime import date
from pathlib import Path
from typing import Any

import pytest
import scripts.check_dependency_updates as check_dependency_updates_module
from scripts.check_dependency_updates import (
    _ACTION,  # pyright: ignore[reportPrivateUsage]
    HTTP_TIMEOUT_SECONDS,
    ROOT,
    SUBPROCESS_TIMEOUT_SECONDS,
    DependencyStatus,
    _action_repo,  # pyright: ignore[reportPrivateUsage]
    _github_latest_tag,  # pyright: ignore[reportPrivateUsage]
    apply_deferrals,
    check_bundled_cross_spawn,
    check_bundled_http_cache_semantics,
    check_bundled_rolldown,
    check_bundled_rolldown_binding,
    check_bundled_tar,
    check_bundled_undici,
    check_bundled_vite,
    check_bundled_ws,
    check_docker_args,
    check_docker_base,
    check_docker_debs,
    check_git_clones,
    check_github_actions,
    check_mruby_manifest,
    check_python_versions,
    check_workflow_downloads,
    docker_base_image,
    load_deferrals,
    main,
    workflow_files,
)


def test_mruby_manifest_tracks_stable_release(tmp_path: Path) -> None:
    docker = tmp_path / "docker"
    docker.mkdir()
    (docker / "third_party.manifest").write_text(
        "mruby-4.0.0|https://github.com/mruby/mruby/releases/download/"
        "4.0.0/mruby-4.0.0.tar.gz|sha256|/opt/mruby-src\n",
        encoding="utf-8",
    )
    result = check_mruby_manifest(tmp_path, lambda _url: ["4.1.0", "4.2.0-rc"])
    assert (result.current, result.latest, result.outdated) == ("4.0.0", "4.1.0", True)


def test_mruby_manifest_deferral_is_loaded_and_applied(tmp_path: Path) -> None:
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    (scripts / "dependency_update_deferrals.json").write_text(
        json.dumps(
            {
                "deferrals": [
                    {
                        "surface": "manifest",
                        "name": "mruby",
                        "latest": "4.1.0",
                        "review_by": "2027-01-01",
                        "reason": "Await target verification.",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    status = DependencyStatus(
        "manifest", "mruby", "4.0.0", "4.1.0", "docker/third_party.manifest", True
    )

    [deferred] = apply_deferrals([status], load_deferrals(tmp_path), date(2026, 12, 6))

    assert deferred.deferred and not deferred.outdated


def test_github_latest_tag_treats_timeout_as_fetch_failure():
    def timed_out(url: str) -> list[str]:
        raise subprocess.TimeoutExpired(["git", "ls-remote", "--tags", url], 1)

    assert _github_latest_tag("actions/checkout", timed_out) == ""


def test_github_latest_tag_matches_prefixed_multi_segment_tags():
    def tags(url: str) -> list[str]:
        return ["jdk-27.0-m1", "jdk-27.0.0.0", "jdk-27.0.0.0-m1a", "jdk-27.0.1.0-m1"]

    latest = _github_latest_tag("ibmruntimes/semeru27-binaries", tags, prefix="jdk-")
    assert latest == "jdk-27.0.0.0"


def test_docker_args_report_fetch_failed_on_timeout():
    def timed_out(url: str) -> list[str]:
        raise subprocess.TimeoutExpired(["git", "ls-remote", "--tags", url], 1)

    def platformio(_url: str) -> dict[str, object]:
        return {"info": {"version": "6.2.0"}}

    statuses = check_docker_args(ROOT, list_remote_tags=timed_out, fetch_json=platformio)
    uv_status = next(status for status in statuses if status.name == "UV_VERSION")
    assert uv_status.latest == "?"
    assert uv_status.note == "fetch failed"
    assert uv_status.outdated is False
    assert uv_status.fetch_failed is True


def test_docker_platformio_pin_uses_pypi_latest() -> None:
    def tags(url: str) -> list[str]:
        return ["0.13.0"]

    def platformio(_url: str) -> dict[str, object]:
        return {"info": {"version": "6.3.0"}}

    statuses = check_docker_args(ROOT, list_remote_tags=tags, fetch_json=platformio)
    status = next(status for status in statuses if status.name == "PLATFORMIO_VERSION")
    assert status.current == "6.2.0"
    assert status.latest == "6.3.0"
    assert status.outdated is True
    assert status.fetch_failed is False


def test_docker_debs_track_debian_sid() -> None:
    def fetch_json(url: str):
        if url == "https://sources.debian.org/api/src/cppcheck/":
            return {
                "versions": [
                    {"version": "2.17.1-2", "suites": ["trixie"]},
                    {"version": "2.23.0-1", "suites": ["sid"]},
                ]
            }
        assert url == "https://sources.debian.org/api/src/pcre2/"
        return {
            "versions": [
                {"version": "10.46-1", "suites": ["trixie"]},
                {"version": "10.49-1", "suites": ["sid"]},
            ]
        }

    statuses = check_docker_debs(ROOT, fetch_json=fetch_json)
    rows = [(s.name, s.current, s.latest, s.outdated) for s in statuses]
    assert rows == [
        ("CPPCHECK_VERSION", "2.23.0-1", "2.23.0-1", False),
        ("PCRE2_VERSION", "10.49-1", "10.49-1", False),
    ]


def test_docker_debs_flag_newer_sid_release() -> None:
    def fetch_json(url: str):
        return {"versions": [{"version": "9.99.0-1", "suites": ["sid"]}]}

    statuses = check_docker_debs(ROOT, fetch_json=fetch_json)
    assert statuses[0].outdated is True
    assert statuses[0].latest == "9.99.0-1"


def test_docker_debs_report_fetch_failed_on_error() -> None:
    def fetch_json(url: str):
        raise OSError("network down")

    statuses = check_docker_debs(ROOT, fetch_json=fetch_json)
    assert statuses[0].latest == "?"
    assert statuses[0].note == "fetch failed"
    assert statuses[0].fetch_failed is True


def test_ubuntu_26_04_digest_pin_is_supported(tmp_path: Path) -> None:
    docker_dir = tmp_path / "docker"
    docker_dir.mkdir()
    (docker_dir / "firmware-tools.Dockerfile").write_text(
        "FROM ubuntu:26.04@sha256:" + "a" * 64 + "\n",
        encoding="utf-8",
    )
    assert docker_base_image(tmp_path) == ("ubuntu", "26.04")

    def tags(_url: str) -> dict[str, object]:
        return {"results": [{"name": "24.04"}, {"name": "26.04"}], "next": None}

    statuses = check_docker_base(tmp_path, fetch_json=tags)
    assert len(statuses) == 1
    assert statuses[0].current == "26.04"
    assert statuses[0].latest == "26.04"
    assert statuses[0].outdated is False
    assert statuses[0].fetch_failed is False


def test_lynis_clone_pin_parsed():
    statuses = check_git_clones(ROOT, list_remote_tags=lambda url: ["3.1.7"])
    lynis = next(status for status in statuses if status.name == "CISOfy/lynis")
    assert lynis.current == "3.1.7"
    assert lynis.latest == "3.1.7"
    assert lynis.outdated is False


def test_git_clones_report_outdated_and_fetch_failed():
    statuses = check_git_clones(ROOT, list_remote_tags=lambda url: ["3.1.7", "3.2.0"])
    lynis = next(status for status in statuses if status.name == "CISOfy/lynis")
    assert lynis.latest == "3.2.0"
    assert lynis.outdated is True

    def failed_tags(url: str) -> list[str]:
        raise OSError(url)

    statuses = check_git_clones(ROOT, list_remote_tags=failed_tags)
    lynis = next(status for status in statuses if status.name == "CISOfy/lynis")
    assert lynis.latest == "?"
    assert lynis.fetch_failed is True
    assert lynis.outdated is False


def test_subprocess_timeout_is_bounded():
    assert SUBPROCESS_TIMEOUT_SECONDS >= HTTP_TIMEOUT_SECONDS > 0


def test_action_statuses_strip_subpath_actions(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    workflow = tmp_path / "lint.yml"
    sha = "2892aa5e19bbd11bc0cff5427e3b750a04d9e3c2"
    workflow.write_text(
        f"- uses: github/codeql-action/upload-sarif@{sha} # v4.38.2\n"
        "- uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1\n",
        encoding="utf-8",
    )

    def fake_workflow_files(_root: Path) -> list[Path]:
        return [workflow]

    monkeypatch.setattr(check_dependency_updates_module, "workflow_files", fake_workflow_files)
    urls: list[str] = []

    def tags(url: str) -> list[str]:
        urls.append(url)
        return []

    statuses = check_github_actions(tmp_path, list_remote_tags=tags)
    assert {s.name for s in statuses} == {
        "github/codeql-action",
        "actions/checkout",
    }
    assert set(urls) == {
        "https://github.com/github/codeql-action",
        "https://github.com/actions/checkout",
    }


def test_every_sha_pinned_workflow_action_is_tracked() -> None:
    def no_tags(_url: str) -> list[str]:
        return []

    statuses = check_github_actions(ROOT, list_remote_tags=no_tags)
    tracked = {s.name for s in statuses if s.surface == "github-actions"}
    pinned: set[str] = set()
    for workflow in workflow_files(ROOT):
        for uses_path, _sha, _comment in _ACTION.findall(workflow.read_text(encoding="utf-8")):
            pinned.add(_action_repo(uses_path))
    assert pinned <= tracked
    assert "github/codeql-action" in tracked


def test_workflow_downloads_track_wheel_tarball_and_trivy(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    workflow = tmp_path / "lint.yml"
    workflow.write_text(
        "- name: actionlint\n"
        "  run: |\n"
        '    curl "https://github.com/rhysd/actionlint/releases/download/v1.7.12/actionlint_1.7.12_linux_amd64.tar.gz"\n'
        "- name: wheel\n"
        "  run: |\n"
        '    wheel="zizmor-1.30.1-py3-none-manylinux_2_28_x86_64.whl"\n'
        '    curl "https://files.pythonhosted.org/packages/ab/cd/$wheel"\n'
        "- uses: aquasecurity/trivy-action@2892aa5e19bbd11bc0cff5427e3b750a04d9e3c2\n"
        "  with:\n"
        "    version: 0.58.0\n"
        "- uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1\n",
        encoding="utf-8",
    )

    def fake_workflow_files(_root: Path) -> list[Path]:
        return [workflow]

    monkeypatch.setattr(check_dependency_updates_module, "workflow_files", fake_workflow_files)

    def fetch_json(_url: str) -> object:
        return {"info": {"version": "9.9.9"}}

    def tags(url: str) -> list[str]:
        return {
            "https://github.com/rhysd/actionlint": ["v1.7.12"],
            "https://github.com/aquasecurity/trivy": ["v0.58.0"],
        }.get(url, [])

    statuses = check_workflow_downloads(tmp_path, fetch_json=fetch_json, list_remote_tags=tags)
    assert {(s.name, s.current) for s in statuses} == {
        ("zizmor", "1.30.1"),
        ("rhysd/actionlint", "v1.7.12"),
        ("aquasecurity/trivy", "0.58.0"),
    }
    assert all(s.surface == "direct-download" for s in statuses)


def test_workflow_downloads_cover_repo_pins() -> None:
    def fetch_json(_url: str) -> object:
        return {"info": {"version": "9.9.9"}}

    def latest_nines(_url: str) -> list[str]:
        return ["v9.9.9"]

    statuses = check_workflow_downloads(ROOT, fetch_json=fetch_json, list_remote_tags=latest_nines)
    rows = {(s.name, s.current) for s in statuses}
    assert ("zizmor", "1.33.1") in rows
    assert ("rhysd/actionlint", "v1.7.12") in rows
    assert ("aquasecurity/trivy", "0.77.0") in rows


def test_uvx_statuses_deduplicated_on_name_and_pin(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    workflow = tmp_path / "lint.yml"
    workflow.write_text(
        "- run: uvx zizmor@1.30.1 --format sarif .\n"
        "- run: uvx zizmor@1.30.1 --format plain .\n"
        "- run: uvx zizmor@1.29.0 --format plain .\n"
        "- run: uvx ruff@0.1.0 check .\n",
        encoding="utf-8",
    )

    def fake_workflow_files(_root: Path) -> list[Path]:
        return [workflow]

    def fake_fetch_json(_url: str) -> object:
        return {"info": {"version": "9.9.9"}}

    def no_tags(_url: str) -> list[str]:
        return []

    monkeypatch.setattr(check_dependency_updates_module, "workflow_files", fake_workflow_files)
    monkeypatch.setattr(
        check_dependency_updates_module,
        "_default_fetch_json",
        fake_fetch_json,
    )
    statuses = check_github_actions(tmp_path, list_remote_tags=no_tags)
    uvx = [(s.name, s.current) for s in statuses if s.surface == "pypi-uvx"]
    assert uvx == [("zizmor", "1.30.1"), ("zizmor", "1.29.0"), ("ruff", "0.1.0")]


def test_main_reports_timeout_as_failure(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    def timed_out(repo_root: Path) -> list[DependencyStatus]:
        raise subprocess.TimeoutExpired(["uv", "lock"], SUBPROCESS_TIMEOUT_SECONDS)

    monkeypatch.setattr(check_dependency_updates_module, "check_dependency_updates", timed_out)
    assert main([]) == 1
    assert "dependency update check failed" in capsys.readouterr().err


def test_main_counts_unknown_fetches_in_json(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
):
    def fetch_failed(_repo_root: Path) -> list[DependencyStatus]:
        return [
            DependencyStatus(
                "github-actions",
                "actions/checkout",
                "sha-pinned",
                "?",
                ".github/workflows",
                False,
                "fetch failed",
                fetch_failed=True,
            )
        ]

    monkeypatch.setattr(
        check_dependency_updates_module,
        "check_dependency_updates",
        fetch_failed,
    )
    report = tmp_path / "report.json"
    assert main(["--repo-root", str(tmp_path), "--json", str(report)]) == 0
    capsys.readouterr()
    assert json.loads(report.read_text(encoding="utf-8"))["unknown_count"] == 1


def test_python_versions_skip_older_legs_when_source_covers_latest(
    tmp_path: Path,
) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nrequires-python = ">=3.12"\n', encoding="utf-8"
    )
    workflows = tmp_path / ".github" / "workflows"
    workflows.mkdir(parents=True)
    (workflows / "ci.yml").write_text(
        "jobs:\n  verify:\n    strategy:\n      matrix:\n"
        '        python-version: ["3.12", "3.13", "3.14", "3.15"]\n',
        encoding="utf-8",
    )
    statuses = check_python_versions(
        tmp_path, list_remote_tags=lambda url: ["v3.12.0", "v3.13.0", "v3.14.0", "v3.15.0"]
    )
    ci_statuses = [status for status in statuses if status.source.endswith("ci.yml")]
    assert ci_statuses
    assert all(not status.outdated for status in ci_statuses)


def test_python_versions_still_flag_source_without_latest(
    tmp_path: Path,
) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nrequires-python = ">=3.12"\n', encoding="utf-8"
    )
    workflows = tmp_path / ".github" / "workflows"
    workflows.mkdir(parents=True)
    (workflows / "ci.yml").write_text(
        "jobs:\n  verify:\n    steps:\n      - uses: actions/setup-python@x\n"
        '        with:\n          python-version: "3.12"\n',
        encoding="utf-8",
    )
    statuses = check_python_versions(
        tmp_path, list_remote_tags=lambda url: ["v3.12.0", "v3.13.0", "v3.14.0", "v3.15.0"]
    )
    ci_statuses = [status for status in statuses if status.source.endswith("ci.yml")]
    assert ci_statuses
    assert all(status.outdated for status in ci_statuses)


def _npm_tarball(undici_version: str) -> bytes:
    import io
    import tarfile

    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        payload = json.dumps({"version": undici_version}).encode("utf-8")
        info = tarfile.TarInfo("package/node_modules/undici/package.json")
        info.size = len(payload)
        archive.addfile(info, io.BytesIO(payload))
    return buffer.getvalue()


def test_check_bundled_undici_flags_removable_swap(tmp_path: Path):
    (tmp_path / "docker").mkdir()
    (tmp_path / "docker" / "tools.Dockerfile").write_text(
        "FROM scratch\nARG UNDICI_VERSION=6.29.1\n", encoding="utf-8"
    )
    payloads: dict[str, dict[str, Any]] = {
        "https://registry.npmjs.org/npm/latest": {"version": "12.3.0"},
        "https://registry.npmjs.org/undici": {
            "versions": {"6.29.0": {}, "6.29.1": {}, "6.30.0": {}, "7.0.0": {}}
        },
    }

    def fetch_json(url: str) -> dict[str, Any]:
        return payloads[url]

    def fetch_bytes(url: str) -> bytes:
        assert url == "https://registry.npmjs.org/npm/-/npm-12.3.0.tgz"
        return _npm_tarball("6.30.0")

    statuses = check_bundled_undici(tmp_path, fetch_json=fetch_json, fetch_bytes=fetch_bytes)
    by_name = {status.name: status for status in statuses}
    bundled = by_name["npm-bundled-undici"]
    assert bundled.outdated
    assert "removable" in bundled.note
    undici = by_name["undici"]
    assert undici.latest == "6.30.0"
    assert undici.outdated


def test_check_bundled_undici_reports_required_swap(tmp_path: Path):
    (tmp_path / "docker").mkdir()
    (tmp_path / "docker" / "tools.Dockerfile").write_text(
        "FROM scratch\nARG UNDICI_VERSION=6.29.1\n", encoding="utf-8"
    )
    payloads: dict[str, dict[str, Any]] = {
        "https://registry.npmjs.org/npm/latest": {"version": "12.2.1"},
        "https://registry.npmjs.org/undici": {"versions": {"6.29.1": {}}},
    }

    statuses = check_bundled_undici(
        tmp_path,
        fetch_json=lambda url: payloads[url],
        fetch_bytes=lambda url: _npm_tarball("6.29.0"),
    )
    by_name = {status.name: status for status in statuses}
    bundled = by_name["npm-bundled-undici"]
    assert not bundled.outdated
    assert "still required" in bundled.note
    assert not by_name["undici"].outdated


def test_check_bundled_ws_tracks_pin(tmp_path: Path):
    (tmp_path / "docker").mkdir()
    (tmp_path / "docker" / "tools.Dockerfile").write_text(
        "FROM scratch\nARG WS_VERSION=8.22.0\n", encoding="utf-8"
    )
    [status] = check_bundled_ws(
        tmp_path, fetch_json=lambda _url: {"versions": {"8.22.0": {}, "8.23.1": {}}}
    )
    assert (status.name, status.current, status.latest) == ("ws", "8.22.0", "8.23.1")
    assert status.outdated


def test_check_bundled_cross_spawn_tracks_pin(tmp_path: Path):
    (tmp_path / "docker").mkdir()
    (tmp_path / "docker" / "tools.Dockerfile").write_text(
        "FROM scratch\nARG CROSS_SPAWN_VERSION=7.1.0\n", encoding="utf-8"
    )
    statuses = check_bundled_cross_spawn(
        tmp_path,
        fetch_json=lambda _url: {"versions": {"7.0.6": {}, "7.1.0": {}, "7.2.0": {}, "8.0.0": {}}},
    )
    assert len(statuses) == 1
    assert statuses[0].name == "cross-spawn"
    assert statuses[0].current == "7.1.0"
    assert statuses[0].latest == "7.2.0"
    assert statuses[0].outdated


def test_check_bundled_tar_and_http_cache_semantics_track_pins(tmp_path: Path):
    (tmp_path / "docker").mkdir()
    (tmp_path / "docker" / "tools.Dockerfile").write_text(
        "FROM scratch\nARG TAR_VERSION=7.5.23\nARG HTTP_CACHE_SEMANTICS_VERSION=4.2.0\n",
        encoding="utf-8",
    )
    payloads: dict[str, Any] = {
        "https://registry.npmjs.org/tar": {"versions": {"7.5.23": {}, "7.5.24": {}, "8.0.2": {}}},
        "https://registry.npmjs.org/http-cache-semantics": {
            "versions": {"4.2.0": {}, "4.3.0": {}, "5.0.0": {}}
        },
    }
    statuses = [
        *check_bundled_tar(tmp_path, fetch_json=lambda url: payloads[url]),
        *check_bundled_http_cache_semantics(tmp_path, fetch_json=lambda url: payloads[url]),
    ]
    actual = [(status.name, status.current, status.latest, status.outdated) for status in statuses]
    assert actual == [
        ("tar", "7.5.23", "7.5.24", True),
        ("http-cache-semantics", "4.2.0", "4.3.0", True),
    ]


def test_default_run_uv_reads_update_lines_from_stderr(tmp_path: Path) -> None:
    fake_uv = tmp_path / "fake-uv"
    fake_uv.write_text(
        "#!/bin/sh\necho 'Update transitive-dep v1.0.0 -> v1.1.0' >&2\n",
        encoding="utf-8",
    )
    fake_uv.chmod(0o755)
    output = check_dependency_updates_module._default_run_uv(  # pyright: ignore[reportPrivateUsage]
        [str(fake_uv)], tmp_path
    )
    assert "Update transitive-dep v1.0.0 -> v1.1.0" in output


def test_check_bundled_vite_rolldown_track_pins(tmp_path: Path):
    (tmp_path / "docker").mkdir()
    (tmp_path / "docker" / "tools.Dockerfile").write_text(
        "FROM scratch\nARG VITE_VERSION=8.3.7\nARG ROLLDOWN_VERSION=1.2.18\n",
        encoding="utf-8",
    )
    payloads: dict[str, Any] = {
        "https://registry.npmjs.org/vite": {"versions": {"8.3.7": {}, "8.3.9": {}, "8.4.4": {}}},
        "https://registry.npmjs.org/rolldown": {
            "versions": {"1.2.18": {}, "1.2.20": {}, "1.5.1": {}}
        },
        "https://registry.npmjs.org/@rolldown/binding-linux-x64-gnu": {
            "versions": {"1.2.18": {}, "1.2.20": {}, "1.5.1": {}}
        },
    }
    statuses = [
        *check_bundled_vite(tmp_path, fetch_json=lambda url: payloads[url]),
        *check_bundled_rolldown(tmp_path, fetch_json=lambda url: payloads[url]),
        *check_bundled_rolldown_binding(tmp_path, fetch_json=lambda url: payloads[url]),
    ]
    assert [status.name for status in statuses] == [
        "vite",
        "rolldown",
        "@rolldown/binding-linux-x64-gnu",
    ]
    assert [status.latest for status in statuses] == ["8.3.9", "1.2.20", "1.2.20"]
    assert all(status.outdated for status in statuses)
