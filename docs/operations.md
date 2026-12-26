# Operations

AgentCanvas with OpenHands SDK 1.66 has a 300-second MCP client deadline.
Run gates or solver jobs expected to take longer through the plugin CLI
from the selected workspace. MCP workers have a 240-second execution budget
so timed-out calls leave time for cleanup before the client deadline.

## AgentCanvas MCP workspace binding

Every MCP tool call requires the absolute path of a workspace registered in
`$HOME/.openhands/workspaces.json` by default. Custom deployments can set
`OH_PERSISTENCE_DIR` in the broker process through operator-controlled
configuration; the bundled MCP configuration does not expand it from
conversation secrets. The registry includes registered projects within the
state's `agent-canvas/workspaces` directory.
The launcher rejects missing, unregistered,
parent and symlink paths. The Docker worker binds only that workspace.
This binding is not authenticated per conversation: the model can name any
registered workspace. Do not register workspaces that this agent must not access.

## 2026-12-26 bundled Node dependency deferrals

The npm-vendored copies are now patched in place to tar 7.5.24 and
http-cache-semantics 4.3.0. The affected pre-patch package was tar 7.5.16
in Emscripten SDK 7.0.3 bundled npm.

tar 7.5.24 is the latest compatible 7.x release. tar 8 is not an in-place
replacement for npm because it removes the callback and Node-stream APIs
that npm and pacote still use, so only the advisory fixed in the 7.x line
(CVE-2026-140242) is cleared by the patch. The v8-only tar advisories in
the bundled Node block remain upstream-owned and expire **2027-01-23**.
Re-scan on an npm/nodejs-wheel/code-server migration to a compatible fixed
bundle or by the expiration date, whichever comes first, and remove the
entries once the findings clear. The http-cache-semantics 4.3.0 patch is a
direct cache-correctness fix and needs no waiver.


## Release process

Set up the `production` environment with at least one required reviewer,
administrator bypass disabled, and exactly one deployment policy: tag
`v*` (no branch policies).

1. Check that `git ls-remote --exit-code --tags origin refs/tags/vX.Y.Z` returns
   status 2 (no matching tag), then merge the version update through a PR.
2. Wait for the main-branch publisher to pass all image gates and attest the
   candidate. Push an unsigned `vX.Y.Z` tag on the verified main commit.
3. After CI and installation smoke pass, approve the `production` deployment.
   Publication rechecks the policy and the exact digest, refuses an existing
   Release (including a draft), and never creates or moves the Git tag.
4. Install from that Git tag as before. The launcher needs a recent GitHub CLI
   (`gh`) and network access to verify the per-version Release metadata and
   resolve the immutable `firmware-tools` digest. The development lock is not a
   fallback for tags that require versioned metadata.

Default-branch installs, exact tag checkouts awaiting publication, and
legacy releases can use the checked-in lock
when both assets are absent and the version tag either lacks the verifier
or has no public Release yet. Once a public Release exists for a tag
containing the verifier, both assets are required. An exact tag checkout
also requires the signed source commit to match its local HEAD. A partial upload,
malformed metadata, failed signature, or network error stops execution
rather than falling back. Neither path resolves a mutable `:latest` tag.

Run the plugin launcher's `prewarm` command with Docker, network access, and
a GitHub CLI that provides `gh attestation trusted-root`. It verifies the Release
assets and pulls the immutable digest. Later commands can verify the cached
signed assets with the cached GitHub trust roots and use the local image offline.
Keep `gh` installed. To fetch and verify fresh metadata, remove the version's
archive under `~/.cache/vibebb/verified-releases/VibeBB/firmware-agent/` and run `prewarm` online. A bad cache fails closed.

The release job publishes the immutable version tag and signed GitHub Release.
A separate protected job verifies the public metadata before moving `:latest`.
If verification or promotion fails, use **Re-run failed jobs** on that run
(or rerun **Verify published Release and promote latest** only). Approve its
`production` deployment if prompted. Do not rerun successful publication:
it refuses to modify the existing Release. A retry will not move `:latest`
back to an older tag once GitHub designates a newer Release as latest.

With a recent `gh` and a local checkout of the published tag, you can also
diagnose verification without changing GitHub or GHCR:

```bash
PYTHONPATH=plugins/firmware/scripts python3 - <<'PY'
import subprocess
from pathlib import Path

from firmware_release_image import IMAGE, resolve

metadata = resolve(Path("plugins/firmware/.plugin/plugin.json"))
commit = subprocess.check_output(
    ["git", "rev-parse", "HEAD"], encoding="utf-8"
).strip()
if metadata.commit != commit:
    raise SystemExit("published metadata does not match the checked-out tag")
print(f"{IMAGE}@{metadata.digest}")
PY
```

Compare the printed digest with the candidate recorded by the release job.
If verification still fails or the digest differs, leave that Release
untouched and publish a fix on a new version tag.

## Docker-only launcher

`firmware_launcher.py` is Docker-only: every command and the MCP server run
inside the digest-pinned `firmware-tools` image. When no image resolves
(neither `FIRMWARE_TOOLS_IMAGE` nor the plugin/repo digests lock), the
launcher prints `{"verdict":"fail","error":"...no firmware-tools image
pinned..."}` and exits non-zero (`doctor --warn` still exits 0); there is
no host-interpreter fallback.


## SBOM attestations

`publish-firmware-images.yml` generates and attests a package-level SPDX-2.3
SBOM for the published tools digest and uploads the full Syft SBOM as a 90-day
workflow-run artifact. The lock records the `sbom_attestation` URL, which
`locked-image-check.yml` verifies when present;
an absent URL warns and continues.
The attested SBOM omits file entries and relationships involving files to
stay below the 16 MiB limit.

## Launcher-side verification

`FIRMWARE_VERIFY_ATTESTATION` accepts `auto` (the default), `require`, or
`off`. Before pulling a lock-provided image, and on every `prewarm`, the
launcher uses `gh attestation verify` with the lock entry and publisher
workflow. `auto` prints one note and skips for an image override, missing
attestation, missing `gh`, or failed `gh auth status`; once verification
starts, failure or timeout prevents the pull. `require` makes skip conditions
errors, while `off` never verifies. Ordinary invocations do not re-verify a
locally present image, and `--warn` doctor paths never verify.

## Container hardening

Three layers were adopted after a comparative evaluation of Lynis,
`docker build --check`, Trivy, Grype, Dockle, and hadolint:

- **Dockerfile lint** (`dockerfile-lint` job in `ci.yml`): hadolint
  v2.15.1 via `hadolint-action` v3.5.0 plus `docker build --check`
  (BuildKit built-in). `.hadolint.yaml` allows only docker.io and
  ghcr.io registries and waives DL3008 (exact deb pins rot when archives
  drop them; downloaded tools are already version+sha256 pinned).
- **Image scan on publish** (`publish-firmware-images.yml`): Trivy
  v0.75.0 via `trivy-action` v0.36.0 scans the pushed digest for
  CRITICAL/HIGH fixable vulnerabilities, secrets, and misconfiguration,
  gated (`exit-code 1`), with SARIF uploaded to code scanning
  (`category: trivy-firmware-tools`) and a full JSON report as an
  artifact. Only the immutable `<sha>-tools` tag is pushed at build
  time. Only the tag workflow promotes `:latest`, after the signed Release
  is published and its image metadata verified. The action is SHA-pinned and `version:` is explicit — the
  March 2026 Trivy supply-chain compromise made both non-negotiable.
- **Weekly audit** (`container-audit.yml`, Mondays 03:52 UTC): pulls the
  pinned digest from `docker/image-digests.json`, re-scans with a fresh
  vulnerability DB (new CVEs against the frozen image), runs the Docker
  CIS compliance report, runs an informational in-image Lynis 3.1.7
  audit, aggregates `container-hardening.json` (artifact), and
  edits/creates a "Container hardening report" issue. The issue closes
  automatically when fixable HIGH/CRITICAL findings reach zero. The
  Lynis Hardening Index is recorded as a trend metric only — its
  denominator shifts with container-skipped tests, so it never gates.

Not adopted, with reasons: `lynis audit dockerfile` (~6 greps, frozen
since 2018, subset of hadolint, hardening index always 1);
Dockle (v0.4.15 stale; its CIS-derived checks are covered by Trivy's
`--compliance docker-cis` report); Grype (equivalent for the SBOM path,
kept as fallback); checkov (redundant third linter); `cisofy/lynis`
Docker image (does not exist — Lynis runs from a pinned git clone);
non-root USER enforcement and HEALTHCHECK enforcement (CI tools images —
deferred policy decisions).

Changelog evaluation for the adopted pins is in the introducing PR.
Suppressions: `.hadolint.yaml` waivers above; `.trivyignore` holds
time-boxed finding IDs — entries must carry an `exp:` date and a
rationale line here when added.

The uv-managed CPython's bundled `pip` payload (vendored urllib3,
msgpack, setuptools — never invoked; dependencies install via `uv` and
the shipped venv is pip-less) is stripped in the `uv python install`
layer. PlatformIO's own `/opt/pio` venv is uv-created without pip and
its `/opt/platformio` runtime environment is pre-warmed at build; the
weekly audit reports any new payload there as a normal finding.

2026-10-29: the refreshed Trivy DB surfaced undici CVE-2026-109383,
CVE-2026-109869 and CVE-2026-87018 inside the emsdk stage's bundled npm
and vite CVE-2026-112942 inside its vendored emscripten node_modules.
undici is patched in place to 6.29.1 (sha256-verified registry tarball;
npm 12.2.1 still vendors 6.29.0) and vite upgraded to 8.3.5 via
`npm --prefix`, following the dashboard-agent patch pattern. The
jar-shaded guava inside `google-closure-compiler-java/compiler.jar`
(CVE-2026-102554) and one new vendored-tsgo stdlib ID
(CVE-2026-111943) cannot be fixed in-repo — both join the waiver set
with `exp:2027-01-28` dates and re-verify on the next emsdk stage bump.

Remaining publish-gate findings are vendored upstream payloads that
runtime tooling requires, covered by `.trivyignore` waivers that expire
2027-01-03 and a matching deferral in
`scripts/dependency_update_deferrals.json` (re-scan and drop cleared
waivers at the next `ESPRESSIF32_PLATFORM` / ESP-IDF bump; the
pebble/emsdk entries expire 2027-01-12 and re-verify at each
`ubuntu:26.04` base-digest / `EMSDK_VERSION` bump):

- `cryptography` 46.0.7 in `tool-esptoolpy/_contrib` and the ESP-IDF
  helper venv (CVE-2026-69247, CVE-2026-69249, GHSA-537c-gmf6-5ccf) —
  esptool invokes it for secure-boot/signing; the fix lands only when
  upstream re-vendors.
- `urllib3` 1.26.20 in the ESP-IDF helper venv (CVE-2025-66418,
  CVE-2025-66471, CVE-2026-21441, CVE-2026-44431, CVE-2026-97687,
  CVE-2026-97689) — idf_tools fetches with it; gates run with
  `--network none`, so it carries no runtime network surface.
- DS-0002/DS-0029 on example Dockerfiles inside
  `framework-espidf/` (never built by this repo).
- `private-key` on upstream mbedtls/openthread test keys inside
  `framework-espidf/` — 354 findings, all published test fixtures.
- QEMU debs (`qemu-system-arm`, `-common`, `-data`,
  `ubuntu-helper-virt-hwe`, `ubuntu-virt`; CVE-2026-3886) and the
  vendored `ecdsa` package (CVE-2024-23342) — unfixable HIGHs with no
  released fix upstream; recorded as expiring acceptances so the
  unfixed count is deliberate, re-evaluated at each ubuntu:26.04
  base-digest and `ESPRESSIF32_PLATFORM` / `ESP_QEMU` bump.
- `/usr/bin/pebble` — Ubuntu archive pebble 2.6.0+ds1-1build1 built
  with Go 1.26.7 (CVE-2026-78667, CVE-2026-78669, CVE-2026-97031); the
  resolute archive still ships that build (verified 2026-10-12), so
  the stdlib HIGHs are unfixable until Ubuntu rebuilds against Go
  >=1.26.9. Waived to 2027-01-12; re-verified on each base-digest
  bump (same posture as circuit-agent's identical binary).
- emsdk vendored payloads — `@typescript/typescript-linux-x64`
  (tsgo) built with Go 1.26.4 (CVE-2026-33818/39821/39822/46600/
  56851/56852/56853/56858/56859/56860/56862 plus the three stdlib 1.26.9
  fixes; 56851 is `golang.org/x/text` v0.38.0 → v0.41.0, surfaced by the
  refreshed Trivy DB on 2026-10-18) and node/npm's upstream bundled deps
  (brace-expansion, browserslist, fast-uri, flatted, ip-address, js-yaml,
  nanoid, picomatch, postcss, source-map-js, tar, undici). emsdk bumped to
  6.0.12 in this change, but 6.0.12 vendors the same Go/node payload
  versions (verified by scanning `emscripten/emsdk:6.0.12` directly)
  — fix lands only when emscripten revendors. Waived to 2027-01-12;
  re-verified on each `EMSDK_VERSION` bump.

The weekly audit runs Lynis as container root (`--user 0`) with the
committed `docker/lynis-container.prf` profile, which skips tests that
are inapplicable inside a container (kernel/systemd/mounts/storage/
network/PAM/accounting are governed by the runtime flags below, not the
image fs). The profile raises the Hardening Index and reduces the
suggestion list to image-actionable items; remaining suggestions are
fixed in the Dockerfile (`UMASK 027` in `/etc/login.defs`, Lynis
AUTH-9328) or silenced only with a documented reason.

`firmware_launcher.py` applies the runtime-hardening flags the
container profile defers to: `--network none`, `--user uid:gid`,
`--cap-drop ALL`, `--security-opt no-new-privileges`. A `--read-only`
root filesystem stays an optional hardening for callers that supply
tmpfs for tools that need scratch space.

### CIS baseline

The Trivy CIS compliance scan reports `DS-0002` (image runs as root) and
`DS-0026` (no `HEALTHCHECK`) on every tools image. Both are waived with
`exp:` entries in `.trivyignore`: these are CI build/tool containers, not
deployed services — workflows that need a non-root UID already run the
image with `docker run --user`, and batch tooling has no health endpoint
to probe. The waivers renew or get re-fixed by Dockerfile changes when
they lapse.

## Local verification

pytest selects subsets directly for a faster local check — `-k <expr>`,
a test path, or `-n 0` to disable the default `-n auto` workers:

```bash
uv run pytest -q tests/test_contract.py
uv run pytest -q -k gates
uv run pytest -q -n 0 tests/test_contract.py::test_loads
```

Run the full `uv run pytest -q` before submitting.

Local `firmware-tools` builds can reuse the CI-warmed registry buildcache; it
is a public `buildcache` tag, so no GHCR login is needed:

```bash
docker buildx build --load \
  -f docker/firmware-tools.Dockerfile -t firmware-tools:local \
  --cache-from type=registry,ref=ghcr.io/vibebb/firmware-tools:buildcache \
  .
```

## CI runner network auditing

CI and image-publishing jobs use `step-security/harden-runner` in audit-only mode. It observes network egress without blocking requests; per-run insights are available in the GitHub Actions job summary.

`dependency-review.yml` additionally requires the repository's
Dependency graph setting (Settings → Advanced Security); the action
fails with "Dependency review is not supported on this repository" when
it is disabled.

SPDX generation prefers the GHCR registry source, writes temporary data under
the runner's temporary directory, and disables file metadata. The publisher
removes file entries and relationships involving files to produce the
package-level SPDX-2.3 SBOM. A guard reports disk space and the attested SBOM
size after transformation and fails above 16 MiB; the full Syft SBOM is
uploaded as a 90-day workflow-run artifact.

## Python canary promotion policy

The `3.15` canary leg in `ci.yml` is advisory: step-level
`continue-on-error` converts its failure into a `::warning::` signal so a
forward-incompatible interpreter never blocks the gate chain. Promote it
to a required matrix leg only when all of these hold:

1. The interpreter is a stable release — release candidates and earlier
   pre-releases stay advisory.
2. Every required dependency publishes wheels carrying the new ABI tag.
   The blockers seen so far are `cadquery-ocp-novtk` (no `cp315` wheels)
   and PyO3-based transitive pins such as `fastuuid` via the OpenHands
   SDK. The leg detects the landing itself: it goes green once wheels
   exist.
3. Three consecutive green runs on main — weekly or push-triggered runs
   with no canary `::warning::` in their logs.

Promotion moves `3.15` into the required version list and drops the
`continue-on-error`/`::warning::` reporting step; record the adoption in
`docs/dependency-updates.md` where that file exists, otherwise in this
section. A regression after promotion is handled like any main CI
failure — the leg does not silently revert to advisory.

## Settings-level posture (recorded decisions)

The following live in repository Settings rather than code; they are
intentional for the solo-maintainer bot-merge workflow and are recorded
here so audits do not re-flag them:

## Dependency update sweep procedure

When sweeping dependencies to latest releases:

1. Refresh `EXPECTED` hashes from the repo's actual canonical files
   (`sha256sum`); never copy a value from another repo.
2. Regenerate every lockfile (`uv.lock` plus language-specific locks).
3. Grep the whole repo for the previous version literals to catch a
   second hardcoded copy outside the checker's covered files.
4. Verify heavyweight pins end-to-end (download the artifact and run it);
   "latest" is not always adoptable.
5. Newly fixable Debian CVEs can land between PR CI and the publish
   gate; done means post-merge publish and CI runs are green.

- 2026-10-29: Added a `pull_request` dry-run rehearsal
  to `publish-firmware-images.yml` and `scripts/trivy_gate_triage.py`.
  Extended the dependency checker with a "bundled" surface tracking the
  undici version vendored inside the latest npm tarball (flags when the
  UNDICI_VERSION swap becomes removable) and newer undici releases.
- 2026-10-29: Added `scripts/lint_workflows_local.sh`, which runs
  the same pinned actionlint + zizmor checks as workflow-lint.yml locally
  before pushing workflow edits.

- 2026-11-14: Added `jsonschema>=4` as a runtime dependency.
  `src/firmware/mcp_server.py` uses `Draft202012Validator` to restore the
  mcp 1.x request-layer inputSchema validation that mcp 2.x dropped —
  `call_tool` validates `arguments` against the tool's `input_schema`
  and returns an `Input validation error` `CallToolResult` on failure.
  The checker covers it as a direct PyPI dependency; no checker change
  needed.

### 2026-11-14 dependency sweep

`openhands-sdk`/`openhands-tools` `==1.59.0` → `==1.62.0`; `mcp`
`>=1.29,<2` → `>=2` (forced — SDK 1.62.0 requires `fastmcp>=4`, whose
slim client extra pins `mcp>=2`); `jsonschema>=4` added (ADR-0015 —
restores the mcp 1.x inputSchema validation mcp 2.x dropped); uv
`0.13.6` → `0.13.8`; ruff → `0.17.5`; pydantic → `2.14.3`; zizmor
`1.32.0`, trivy `0.76.2`; harden-runner v2.22.4; docker/login-action
v4.8.0; codeql-action v4.39.3. `src/firmware/mcp_server.py` migrated to
the mcp 2.x API (`on_list_tools`/`on_call_tool`, snake_case params) and
validates `arguments` against each tool's `input_schema` before
dispatch. ESP_QEMU `esp-develop-9.2.2-20260417` →
`esp-develop-9.2.2-20261109` (asset re-pinned, sha256 verified). The
emsdk bundled-undici tarball swap stays: the pinned emsdk image
bundles npm 11.17.0, which still vendors undici 6.26.0 (only the
latest npm release — 12.2.2 — vendors the fixed 6.29.1, which is what
`check_bundled_undici` tracks). Full changelog review:
`docs/research/sdk-v1.62.0-feature-evaluation.md`.

- 2026-11-29: Dependency sweep. sdk/tools `==1.63.1` -> `==1.64.1`, uv `==0.13.9`
  -> `==0.13.10`, zizmor `1.32.0` -> `1.33.1`, codeql-action v4.39.5,
  anchore/sbom-action v0.24.4 where used. Repo-specific updates: no repo-specific candidate beyond the family sweep.
  Full changelog review:
  [SDK v1.64.1 feature evaluation](research/sdk-v1.64.1-feature-evaluation.md).

- 2026-11-30: Dependency sweep. sdk/tools `==1.64.1` -> `==1.65.0`;
  Python lockfiles regenerated with current compatible transitive versions.
  Full changelog review:
  [SDK v1.65.0 feature evaluation](research/sdk-v1.65.0-feature-evaluation.md).

- 2026-12-10: Dependency sweep. sdk/tools `==1.66.0` -> `==1.67.0`,
  codeql-action v4.39.5 -> v4.39.6; Python lockfiles regenerated without a
  broad transitive upgrade. Ubuntu 27.04 is recorded as a deferral pending release/toolchain validation.
  Full changelog review:
  [SDK v1.67.0 feature evaluation](research/sdk-v1.67.0-feature-evaluation.md).

- 2026-12-26: Dependency sweep. mcp `2.3.0` -> `2.4.1`, harden-runner `v2.24.0` -> `v2.24.1`, and Python lockfiles were regenerated with uv 0.14.0, including checker-visible transitive maintenance updates. Heavyweight external artifacts were downloaded and hash-verified before pinning. The dependency checker reports zero non-deferred outdated rows after the sweep. Full changelog review: [dependency sweep 2026-12-26](research/dependency-sweep-2026-12-26.md).
  Repo-specific updates: Cppcheck `2.22.0-1` -> `2.23.0-1`, its required PCRE2 runtime pinned at `10.49-1`, ws `8.23.3` -> `8.23.4`, npm-vendored tar `7.5.24`, http-cache-semantics `4.3.0`, and Espressif platform `espressif32@7.1.3` -> `espressif32@9.0.0` (ESP-IDF 6.1.1, prebuilt esptool 5.4).

- 2026-12-18: Dependency sweep. sdk/tools `==1.67.0` -> `==1.73.1`,
  uv `==0.13.13` -> `==0.14.0`, pytest-xdist `3.8.0` -> `3.9.0`,
  ruff `0.17.6` -> `0.17.8`, and codeql-action v4.39.6 -> v4.39.7.
  Python lockfiles were regenerated with uv 0.14.0, including checker-visible
  transitive maintenance updates.
  The dependency checkers now parse uv dry-run update lines from stderr as well
  as stdout because uv 0.14.0 emits those lines on stderr; this keeps the
  transitive-drift surface exhaustive.
  Full shared changelog review:
  [SDK v1.73.1 feature evaluation](research/sdk-v1.73.1-feature-evaluation.md).
  Repo-specific updates: mruby `4.1.0` -> `4.1.1` and ws `8.23.1` ->
  `8.23.3`. mruby 4.1.1 is security-only and changes no bytecode format,
  Prism parser surface, host gem set, or `mrbc` invocation. ws 8.23.2/8.23.3
  fix remote memory-exhaustion/uncaught-exception DoS paths and handshake
  validation; the existing same-major vendored npm patch remains the right
  integration mechanism.

2026-12-18 publish-gate follow-up: the refreshed Trivy DB reports
CVE-2026-140097 in the emsdk-vendored vite 8.3.5. The image now patches
the vendored package closure to vite 8.3.8 plus rolldown and its Linux x64
binding 1.2.19 from sha256-verified npm tarballs; vite 8.3.6 through 8.3.8
and rolldown 1.2.17 through 1.2.19 changelogs were reviewed and contain no
API adoption needed by the Emscripten tooling. The checker tracks the
compatible vite 8.3.x and rolldown 1.2.x patch lines for these
upstream-internal emsdk packages. The feature-bearing vite 8.4.x and
rolldown 1.5.x lines are not adopted here; they belong to a future emsdk
rebase or a full vendored-closure review rather than a hidden deferral.
CVE-2026-97044/97047/97048/97049/97053
remain in the vendored tsgo Go runtime. The same Go stdlib advisory
set, plus CVE-2026-97050, appears in Ubuntu's `/usr/bin/pebble` binary. The
pinned emsdk stage is current and the Ubuntu archive has not rebuilt pebble
with a fixed Go toolchain, so the IDs are waived to 2027-03-18 and re-verified
on the next emsdk or ubuntu:26.04 base-stage bump.

2026-12-18 publish-cache hardening: the tools-image publish build now passes a
per-run `SECURITY_UPDATE_CACHE_BUSTER` build argument and the Dockerfile uses it
in the final apt security-refresh layer. This preserves cache reuse for heavy
toolchain/dependency layers while preventing a stale cached apt layer from
hiding security fixes that were published after the pinned base digest. Local
builds keep the deterministic `local` default.

2026-12-18 dependency-checker hardening: bundled npm package latest-version
selection now ignores prerelease versions instead of failing the whole lookup,
so a beta in a later major cannot hide stable patch drift in the pinned major.
