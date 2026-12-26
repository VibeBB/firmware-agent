# Dependency update review

## 2026-12-26 update (mcp 2.4.1, harden-runner v2.24.1)

mcp `2.3.0` -> `2.4.1`, harden-runner `v2.24.0` -> `v2.24.1`, and Python lockfiles were regenerated with uv 0.14.0, including checker-visible transitive maintenance updates. Heavyweight external artifacts were downloaded and hash-verified before pinning. The dependency checker reports zero non-deferred outdated rows after the sweep. Full changelog review: [dependency sweep 2026-12-26](research/dependency-sweep-2026-12-26.md).
Repo-specific updates: Cppcheck `2.22.0-1` -> `2.23.0-1`, its required PCRE2 runtime pinned at `10.49-1`, and ws `8.23.3` -> `8.23.4`.

## 2026-12-18 update (sdk 1.73.1, uv 0.14.0, codeql-action v4.39.7)

sdk/tools `==1.67.0` -> `==1.73.1`, uv `==0.13.13` -> `==0.14.0`,
pytest-xdist `3.8.0` -> `3.9.0`, ruff `0.17.6` -> `0.17.8`, and
codeql-action v4.39.6 -> v4.39.7. Python lockfiles were regenerated with
uv 0.14.0, including checker-visible transitive maintenance updates. The
dependency checker now parses uv dry-run update lines from stderr as well as
stdout because uv 0.14.0 emits those lines on stderr; this keeps the
transitive-drift surface exhaustive.
Full shared changelog review:
[SDK v1.73.1 feature evaluation](research/sdk-v1.73.1-feature-evaluation.md).

Repo-specific updates: mruby `4.1.0` -> `4.1.1` and ws `8.23.1` -> `8.23.3`. mruby is a security-only memory-safety release. ws 8.23.2/8.23.3 fix close-frame and DoS-related behavior in the vendored Emscripten npm patch without changing the patch mechanism.

## 2026-12-06 mruby compiler update

- [mruby 4.1.0](https://github.com/mruby/mruby/blob/4.1.0/NEWS.md):
  use the SHA-256-pinned release archive, which includes Prism. Adopt
  compiler, code-generation and build fixes through the existing
  `mrbc` invocation. The bytecode format is still RITE 0400; keep the
  pinned mruby/c VM and device API unchanged. New host mruby gems,
  language APIs and runtime options are not part of the mruby/c target.

## 2026-12-06 tooling update

- [Ubuntu 26.04](https://hub.docker.com/_/ubuntu): refresh the Resolute
  LTS image from the October 24 base to the November 23 base. Keep the
  supported LTS release and its package baseline; the official 27.04 tag
  is the `devel` image, not a stable release.

- [Emscripten SDK 7.0.2–7.0.3](https://github.com/emscripten-core/emsdk/compare/7.0.1...7.0.3):
  adopt the SDK path fixes and rebuild with the pinned compiler. The removed
  SCons integration, WebGL changes, and new host support do not affect the
  current WASM build commands. The vendored npm and Emscripten dependencies
  still need the same-major updates below.

- [uv 0.13.11](https://github.com/astral-sh/uv/releases/tag/0.13.11),
  [0.13.12](https://github.com/astral-sh/uv/releases/tag/0.13.12), and
  [0.13.13](https://github.com/astral-sh/uv/releases/tag/0.13.13): adopt
  credential selection/redaction, archive extraction, and resolver fixes
  through the existing required version. Keep preview indexes and lockfile
  features disabled; no package-index migration or Pyodide build is needed.
  The managed Python refresh does not change the selected Python minor.
- [Harden-Runner v2.24.0](https://github.com/step-security/harden-runner/releases/tag/v2.24.0):
  adopt the network attribution, DNS, and cache-mode fixes without changing
  network policy or enabling the enterprise Secure Registry.
- [setup-uv v10.4.1](https://github.com/astral-sh/setup-uv/releases/tag/v10.4.1)
  and [v10.4.2](https://github.com/astral-sh/setup-uv/releases/tag/v10.4.2):
  adopt the checksum refresh and version-manifest mirror fix. Keep the current
  mirror policy and resolve the version from the project pin where configured.

- [Trivy 0.77.0](https://github.com/aquasecurity/trivy/compare/v0.76.2...v0.77.0):
  adopt containerd image export, Node lockfile parsing, and secret detection
  fixes through the binary update. Keep existing scanners, severities, and
  exception handling; the new crypto scanner is not enabled.
- [OpenHands SDK and tools 1.67.0](https://github.com/OpenHands/software-agent-sdk/releases/tag/v1.67.0):
  adopt the pause and condensation fixes for SDK conversations, URL-safe
  Fernet derivation, and fail-closed settings reads in server builds. Existing
  encrypted tokens retain the same key bytes. Keep the configured models and
  gateway metadata behavior; this update does not deploy the remote server.

- [undici 6.29.2](https://github.com/nodejs/undici/compare/v6.29.1...v6.29.2):
  adopt proxy credential, redirect, and connection handling fixes in bundled
  npm without changing its vendored major.
- [cross-spawn 7.1.2](https://github.com/moxystudio/node-cross-spawn/compare/v7.1.0...v7.1.2):
  adopt the 7.1.1 Windows quoting and 7.1.2 batch resolution fixes. Do not
  replace the bundled CommonJS API with the upstream 8.x ESM API.
- [ws 8.23.1](https://github.com/websockets/ws/compare/8.22.0...8.23.1):
  adopt the cap on automatically queued pongs, stricter handshake parsing,
  and redirect error fixes in the Emscripten runtime with the existing ws API.

Run the report locally with:

```bash
uv sync --locked
uv run python scripts/check_dependency_updates.py \
  --markdown /tmp/firmware-dependencies.md \
  --json /tmp/firmware-dependencies.json
```

The report checks direct PyPI dependencies and locked transitive drift, the uv
pin, GitHub Actions SHA pins (including subpath actions such as
`github/codeql-action/upload-sarif`), pinned `uvx` tools, Docker ARG pins,
Docker `.deb` pins, the Ubuntu base tag, `git clone --branch` pins inside workflows,
direct-download pins inside workflows (release-asset URLs, PyPI wheel
filenames, and trivy `version:` inputs on aquasecurity actions), and
Python-version support. Review any candidate against the upstream release notes,
update the source pin, regenerate `uv.lock` with uv rather than editing it by
hand, and run the CI-equivalent checks and firmware-tools image smoke.

`ESP_QEMU_RELEASE` is compared against the latest `esp-develop-X.Y.Z-YYYYMMDD`
tag of `espressif/qemu` and `ESPRESSIF32_PLATFORM` against the latest
`platformio/platform-espressif32` release, so new upstream releases surface in
the weekly report. The remaining Dockerfile surfaces require manual review
before changing:

- `ESP_QEMU_ASSET` and `ESP_QEMU_SHA256` must be re-verified against the
  upstream release whenever `ESP_QEMU_RELEASE` moves (asset URL and checksum
  travel with the tag).
- The Docker `PLATFORMIO_VERSION` ARG is compared with PyPI.
- `CPPCHECK_VERSION` is compared with the cppcheck version published in
  Debian unstable (sid) via `sources.debian.org`. The Dockerfile fetches
  `cppcheck_${CPPCHECK_VERSION}_amd64.deb` from a snapshot.debian.org
  archive URL instead of the resolute apt package so the image tracks
  upstream releases ahead of the Ubuntu cycle; sid is never added to
  `sources.list` and its `Depends` resolve from resolute. When the
  weekly report flags a newer sid upload, refresh the version, the
  snapshot URL, and `CPPCHECK_DEB_SHA256` together (the snapshot URL
  already contains the new filename, so only the version-driven parts
  change).
- The Ubuntu base-image digest is a security pin. Review the upstream image
  digest and supported `26.04` tag together; do not update the digest from a
  local build or an unverified mirror.

The Docker-base checker handles Ubuntu release tags generically and selects
the latest `xx.04` tag. Its tests cover the digest-pinned `26.04` base; no
version-specific checker target is needed when the Ubuntu LTS tag changes.

## 2026-11-30 update (sdk 1.65.0)

sdk/tools `==1.64.1` -> `==1.65.0`. Python lockfiles were regenerated
with current compatible transitive versions. No GitHub Actions, uv, zizmor,
or workflow pins moved in this round. Full changelog review:
[SDK v1.65.0 feature evaluation](research/sdk-v1.65.0-feature-evaluation.md).

## 2026-11-29 update (sdk 1.64.1, uv 0.13.10, zizmor 1.33.1, codeql v4.39.5)

sdk/tools `==1.63.1` -> `==1.64.1`, uv `==0.13.9` -> `==0.13.10`,
zizmor `1.32.0` -> `1.33.1`, codeql-action v4.39.4 -> v4.39.5,
anchore/sbom-action v0.24.3 -> v0.24.4 where used. Python lockfiles were
regenerated with current transitive versions. Repo-specific updates: no repo-specific candidate beyond the family sweep.
Full changelog review:
[SDK v1.64.1 feature evaluation](research/sdk-v1.64.1-feature-evaluation.md).

## 2026-11-21 update (sdk 1.63.1, uv 0.13.9, actions v5.0.1/v2.6.0/v4.39.4/v2.23.0/v10.4.0)

| Component | From -> to | Changelog review decision |
| --- | --- | --- |
| openhands-sdk / openhands-tools | 1.62.0 -> 1.63.1 | All PRs in `v1.62.0..v1.63.1` reviewed ([evaluation](research/sdk-v1.63.1-feature-evaluation.md)). Plugin-hook dedupe on double load, disabled-plugin cleanup on resume, parent secret sources into task sub-agents, image-loss rejection, MCP auto-negotiation, and the litellm 1.108.3 import fix adopted implicitly. Experimental-features/reactions/factories flags not adopted (no agent-server wiring). |
| uv | 0.13.8 -> 0.13.9 | Adopted across `required-version`, Dockerfile ARG+digest, setup-uv `version:` input, THIRD_PARTY_NOTICES. |
| GitHub Actions | harden-runner v2.23.0, setup-uv v10.4.0, codeql-action v4.39.4, dependency-review-action v5.0.1, scorecard-action v2.6.0 | Adopted as pin bumps; `EXPECTED` in `check_shared_workflows.py` refreshed from the canonical files. setup-uv `require-checksums` and scorecard `fail_on_publish_error` evaluated, not adopted. |
| filelock override | `filelock>=4.2.1` -> dropped | litellm 1.108.3 (SDK constraint-dependencies pin) allows filelock<5; lock resolves 4.2.12. |
| pydantic / ruff / transitive drift | -> 2.14.4 / 0.17.5-0.17.6 | Lock drift via `uv lock --upgrade`. |
| undici swap | stays 6.29.1 | Deferral `latest` refreshed to `6.29.1 (npm 12.2.3)`; swap retained while the pinned emsdk stage bundles npm<12.2.2. emsdk 7.0.0 deferred pending Trivy re-scan. |

## 2026-11-22 update (emsdk 7.0.1)

Emscripten SDK `6.0.13` -> `7.0.1` (`EMSDK_VERSION` + `EMSDK_DIGEST`
re-pinned). Upstream changelog 6.0.13..7.0.1 reviewed: JS tools rebundled
with rolldown, embind link-time invokers, `struct_info.json` cDefines
exposed as const JS symbols, zlib port 1.3.2 -> 1.4, Safari pthreads
`emscripten_get_now` fix, JSPI minimum-browser defaults — no removal that
touches the `hal emscripten` WASM legs or the bundled-node runner.

Vendored-toolchain re-scan (Trivy 0.76.2, CRITICAL/HIGH,
`emscripten/emsdk:7.0.1` scanned directly): the vendored tsgo binary is
still built with Go 1.26.4 (all 15 stdlib/x/text waivers carry over),
the google-closure-compiler jar still shades guava 33.4.6-jre
(CVE-2026-102554 waiver carries over), and the bundled npm 11.17.0 tree
still ships brace-expansion 5.0.6, tar 7.5.16 (CRITICAL), ip-address,
picomatch and undici 6.26.0 — so every existing `.trivyignore` waiver
stays, and the undici 6.29.1 in-place swap remains required. Vendored
`vite` is 8.3.5 in the new stage — already the CVE-2026-112942 fix
version — so the `npm --prefix ... vite@8.3.5` forced-install RUN was
dropped (same outcome as dashboard-agent's emsdk 7.0.0 re-scan).

## Workflow git clone pins

`container-audit.yml` clones `CISOfy/lynis` at `git clone --depth 1 --branch
3.1.7` for the informational Lynis audit. The checker treats
`git clone --branch <ref>` pins inside workflows as a `git-clone` surface and
compares each ref against the upstream repo's highest semver tag, so a new
Lynis release surfaces in the weekly report.

Deferrals and their review dates are tracked in
`scripts/dependency_update_deferrals.json`. A deferred candidate still needs
an owner to revisit it by the listed date; deferrals do not change source
pins.

## 2026-11-14 update (sdk 1.62.0, mcp 2.x, uv 0.13.8, ESP_QEMU)

sdk `==1.59.0` -> `==1.62.0` (sdk + tools), `mcp>=1.29,<2` -> `>=2`
(forced: SDK 1.62.0 requires `fastmcp>=4`, whose `fastmcp-slim[client]`
extra pins `mcp>=2`), `jsonschema>=4` added (ADR-0015 restores the mcp
1.x inputSchema validation mcp 2.x dropped), uv `==0.13.6` ->
`==0.13.8`, ruff `0.17.3` -> `0.17.5`, pydantic `2.14.1` -> `2.14.3`,
trivy `v0.76.1` -> `v0.76.2`, zizmor `1.31.1` -> `1.32.0`,
harden-runner v2.22.x -> v2.22.4, docker/login-action v4.7.0 -> v4.8.0,
codeql-action -> v4.39.3. Full changelog review:
[SDK v1.62.0 feature evaluation](research/sdk-v1.62.0-feature-evaluation.md).

ESP_QEMU `esp-develop-9.2.2-20260417` -> `esp-develop-9.2.2-20261109`
(asset + sha256 re-pinned). The emsdk bundled-undici tarball swap stays: the pinned emsdk
image bundles npm 11.17.0 (undici 6.26.0); only the latest npm release
(12.2.2) vendors the fixed 6.29.1 that `check_bundled_undici` tracks. The mcp 2.x
deferral was consumed by this migration; remaining deferrals
(ESPRESSIF32_PLATFORM, Python 3.15 default) are unchanged.

## 2026-10-29 update (sdk 1.59.0, uv 0.13.6, emsdk 6.0.13)

sdk `==1.55.1` -> `==1.59.0` (sdk + tools), uv `==0.13.1` -> `==0.13.6`,
pytest `9.1.1` -> `9.2.0`, ruff `0.17.x` -> `0.17.3` (lock), trivy
`v0.76.0` -> `v0.76.1`, codeql-action v4.39.0 -> v4.39.1, harden-runner
v2.22.1 -> v2.22.3, setup-uv v10.3.0 -> v10.3.3, docker/login-action
v4.6.0 -> v4.7.0. Full changelog review:
[SDK v1.59.0 feature evaluation](research/sdk-v1.59.0-feature-evaluation.md).
Deferrals unchanged (mcp 2.x, Python 3.15 default, Tauri 3.0.0-alpha where
applicable); the mcp deferral reason now cites SDK 1.59.0.

Emscripten SDK `6.0.12` -> `6.0.13` (digest re-pinned).
Base image `ubuntu:26.04` digest re-pinned to the current tag digest.

## 2026-10-18 update (sdk 1.55.1, uv 0.13.1)

sdk `==1.54.0` -> `==1.55.1` (sdk + tools), uv `==0.13.0` -> `==0.13.1`,
zizmor `1.30.1` -> `1.31.1`, trivy `v0.75.0` -> `v0.76.0`, codeql-action
v4.38.3 -> v4.39.0. Full changelog review:
[SDK v1.55.1 feature evaluation](research/sdk-v1.55.1-feature-evaluation.md).
Deferrals unchanged (mcp 2.x, Python 3.15 default, Tauri 3.0.0-alpha where
applicable); reasons refreshed to cite SDK 1.55.1.

## 2026-10-08 update (GitHub Actions pins)

Bumped `step-security/harden-runner` v2.21.1 -> v2.22.1,
`actions/upload-artifact` v7.0.1 -> v7.0.2 and
`actions/download-artifact` v8.0.1 -> v8.0.2 (sha+comment pins in all
workflows; canonical-file EXPECTED hashes refreshed in
`scripts/check_shared_workflows.py`). Changelog review: harden-runner
v2.22.0 adds Linux ARM64 community-tier support, GHES self-hosted VM
support and macOS/Windows deny-list entries, and v2.22.1 fixes
security-rule initialization and connectivity on GHES self-hosted
runners — nothing to adopt (runners are ubuntu-26.04 x86_64 GitHub-hosted
with an audit egress policy); upload/download-artifact improve HTTP 429
retry handling honoring Retry-After — internal improvement, no usage
change. Added python-version deferrals for the
3.12/3.13 floor rows (pyproject.toml + ci.yml matrix) with review_by
2027-01-08; the mcp deferral is unchanged (SDK 1.54.0 still caps mcp<2 via
fastmcp).

## 2026-10-07 update (sdk 1.54.0)

Bumped `openhands-sdk`/`openhands-tools` 1.52.0 -> 1.54.0 (`sdk-check`
group, `uv.lock` regenerated — no other pins moved). Adoption decisions are
recorded per upstream change in
[SDK v1.54.0 feature evaluation](research/sdk-v1.54.0-feature-evaluation.md):
everything repo-facing was adopted implicitly or not applicable; the new
canvas-extension icon endpoint was not adopted (VibeBB plugins are
AgentCanvas plugins, not canvas extensions). The mcp deferral was refreshed
citing SDK 1.54.0 — `fastmcp>=3.2.0,<4` still caps `mcp<2`.

## 2026-10-05 update (sdk 1.52.0)

Bumped `openhands-sdk`/`openhands-tools` 1.51.0 -> 1.52.0 (`sdk-check`
group, `uv.lock` regenerated — no other pins moved). Adoption decisions are
recorded per upstream change in
[SDK v1.52.0 feature evaluation](research/sdk-v1.52.0-feature-evaluation.md):
everything repo-facing was adopted implicitly or not applicable; no feature
required a repo change. The mcp deferral was refreshed citing SDK 1.52.0 —
`fastmcp>=3.2.0,<4` still caps `mcp<2`.

## 2026-10-03 scheduled update

Bumped `openhands-sdk`/`openhands-tools` 1.50.1 -> 1.51.0 and uv
0.12.21 -> 0.12.22 (`required-version`, Dockerfile `UV_VERSION`/`UV_DIGEST`,
THIRD_PARTY_NOTICES). ruff was already locked at 0.16.10 and
`anchore/sbom-action` already at v0.24.3, so no pin moved for either.
Adoption decisions are recorded per upstream change in
[SDK v1.51.0 feature evaluation](research/sdk-v1.51.0-feature-evaluation.md):
everything repo-facing was inherent or lock-only; the new agent-profiles
API was not adopted (plugins use `LLMProfileStore`), and `UV_PYTHON_ARCH`
was not adopted (x86_64-only builds). The mcp deferral was refreshed to
`latest: 2.3.0` citing SDK 1.51.0 — `fastmcp>=3.2.0,<4` still caps `mcp<2`.

## Decisions - 2026-10-04 round

Adopted now:

| Component | From | To | Evaluation |
|-----------|------|----|------------|
| uv | 0.12.22 | 0.13.0 | Point release; dependency resolution and managed-Python fixes. No workflow changes required. |
| Python pins | 3.12 | 3.14 | `uv python install` / `uv venv --python` / `python3.x` / `.python-version` now resolve 3.14; ci.yml matrix gains a 3.14 leg. |
| Python 3.15 | - | canary leg | Experimental matrix leg runs each step with `continue-on-error`; a `::warning::` annotation records forward-compat failures without failing the check. |

Deferred:

| Candidate | Reason | Re-check |
|-----------|--------|----------|
| Python 3.15 as default | `openhands-sdk` -> `litellm` -> `fastuuid==0.14.0` ships only an sdist whose bundled PyO3 fails to build on 3.15 (`uv sync` fails at maturin, verified 2026-10-12). `pydantic-core>=2.50` ships cp315 wheels, so fastuuid is the sole blocker. The canary leg detects when a 3.15-capable fastuuid lands. | After 3.15 GA (2026-10-09) and a PyO3 0.27-wheel fastuuid release. |
