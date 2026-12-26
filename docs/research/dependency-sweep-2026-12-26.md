# Dependency sweep evaluation — 2026-12-26

Scope: all dependency surfaces reported by this repository's
`scripts/check_dependency_updates.py`. The lockfile was regenerated with the
pinned uv 0.14.0, heavyweight external artifacts were downloaded and hash
verified where applicable, and the checker was rerun after the edits with
zero non-deferred outdated rows and zero fetch failures.

## Common MCP and Python evaluation

### mcp / mcp-types 2.3.0 -> 2.4.1

The complete 2.4.0 and 2.4.1 release notes were reviewed.

2.4.0 adds a batteries-included client OAuth API, provisional Agent Skills
support, public protocol-extension points, typed middleware, richer client
and server controls, faster bounded validation, stricter Host/Origin
validation, OAuth interoperability fixes, and dedicated transport-error
subclasses. Compatibility changes include requiring Python 3.11+ (3.10 is
dropped), compact JSON serialization for non-string structured content,
changed protocol/error behavior in several HTTP paths, cancellation of
Streamable HTTP sessions when the client context closes, and new
deprecation warnings.

The plugins already require Python 3.12+ and expose deterministic local
stdio MCP tools. The OAuth client, Skills extension, custom protocol
extension API, and middleware are not adopted: authentication and skill
installation belong to the OpenHands/AgentCanvas host boundary, and adding
parallel extension machinery would conflict with the repository rule to
delegate agent infrastructure to the OpenHands SDK. Dedicated transport
error subclasses are useful but no current stdio server path retries remote
HTTP sessions, so there is no call-site to migrate. The validation,
serialization, Host/Origin, and error-handling hardening is adopted
implicitly through the runtime update. The existing explicit JSON-schema
input validation remains necessary because it is a repository invariant.

2.4.1 additionally bounds nested JSON decoding before Pydantic validation,
bounds multi-select elicitation lists, truncates formatted Rich log
messages, and disables expensive keyword highlighting. These are
denial-of-service hardening fixes and are adopted without invocation
changes.

### step-security/harden-runner v2.24.0 -> v2.24.1

The release notes were reviewed. v2.24.1 suppresses enterprise-tier
diagnostic logs in post-job output for public repositories, enables file
monitoring on supported third-party Linux runners, and updates seven
dependencies for security vulnerabilities. The repositories run audit mode
on GitHub-hosted Linux runners; no workflow egress policy or enterprise
feature changes. The security dependency refresh is adopted as a SHA and
comment pin update across the family, and the canonical shared-workflow
hashes were refreshed from each repository's actual files.

### Transitive Python maintenance updates

The remaining `uv.lock` moves were reviewed as maintenance updates from
upstream changelogs/release metadata. They are transitive support libraries
of the OpenHands SDK/MCP/tooling chain rather than direct product APIs. No
repository feature is adopted from them; adoption is limited to the tested
lock refresh.

| Package(s) | Move | Evaluation |
| --- | --- | --- |
| authlib | 1.9.12 -> 1.10.0 | Authentication-library maintenance pulled by the SDK chain; no direct use. |
| boto3 / botocore / s3transfer | 1.45.3 -> 1.45.8 / 0.19.4 -> 0.19.5 | AWS service-model and transfer fixes; no direct use. |
| cyclopts | 5.8.0 -> 5.10.0 | CLI support-library maintenance; no direct use. |
| fakeredis | 2.41.0 -> 2.42.0 | Test-support compatibility fixes; no product API. |
| fastmcp / fastmcp-slim | 4.2.10 -> 4.2.11 | MCP-stack alignment fixes consumed through OpenHands. |
| filelock | 4.6.2 -> 4.7.0 | Locking maintenance; no direct use. |
| griffelib | 2.4.1 -> 2.5.0 | Static-analysis support-library maintenance. |
| httpx2 / httpcore2 / hyperframe | 2.18.1 -> 2.18.2 / 6.1.0 -> 6.2.1 | HTTP transport/framing correctness fixes. |
| litellm | 1.108.33 -> 1.108.35 | Constraint-limited provider metadata/runtime fixes; newer PyPI lines remain outside the OpenHands SDK constraint. |
| posthog | 8.17.12 -> 8.20.1 | Telemetry dependency maintenance inside the SDK chain; no configuration change. |
| protobuf | 7.37.0 -> 7.37.1 | Binary/runtime patch. |
| pygments | 2.21.0 -> 2.21.1 | Lexer/display patch. |
| pypdf / pypdfium2 | 7.4.1 -> 7.4.2 / 5.15.2 -> 5.16.0 where present | PDF parsing/rendering maintenance. |
| python-multipart | 0.0.36 -> 0.0.37 | Multipart parser patch. |
| regex | 2026.12.10 -> 2026.12.25 | Regex engine maintenance. |
| reportlab | 5.1.3 -> 5.2.0 | PDF-generation maintenance. |
| rpds-py | 2026.9.1 -> 2026.12.2 | Persistent data-structure backend maintenance. |
| soupsieve | 4.1.5 -> 4.1.6 | CSS selector patch. |
| sse-starlette | 4.0.1 -> 4.0.2 | SSE compatibility patch. |
| starlette | 1.10.0 -> 1.11.2 | Web-framework maintenance consumed transitively. |

## Repository-specific evaluation: Cppcheck 2.22.0 -> 2.23.0 and ws 8.23.3 -> 8.23.4

The official Cppcheck 2.23 release notes were reviewed. New portability
warnings and `operatorEqToSelf` move-assignment support are adopted
implicitly through the existing `--enable=warning,style,performance,portability`
invocation. Crash, ValueFlow, cache, suppression, template and literal-handling
fixes improve analysis reliability without invocation changes. The PCRE ->
PCRE2 migration affects the optional rules engine; this repository does not
ship custom PCRE rules, so no rule migration is needed. The deprecated
`--clang` option is not used. Conditional findings moving from `error` to
`warning` severity do not weaken the gate because contracts already fail on
both `error` and `warning` (the examples also include `portability`). The
new HTML explorer report is not adopted because the deterministic gate
consumes XML v2 only.

`ws` 8.23.4 fixes two remote denial-of-service vulnerabilities in the
vendored Emscripten Node runtime path (payload-limit decompression abort and
quadratic-time buffered-chunk processing). It is adopted as a hash-pinned
security patch; the in-place swap mechanism is unchanged.

## Follow-up runtime dependency evaluation: PCRE2 10.49-1

Cppcheck 2.23.0-1 declares `libpcre2-8-0 (>= 10.47)`, while Ubuntu 26.04
provides only 10.46. The complete upstream PCRE2 10.47, 10.48 and 10.49
changelogs were reviewed before pinning the same Debian snapshot source.
10.47 adds pattern-recursion capture returns, `pcre2_next_match`, improved
compile diagnostics, `$+` substitution, AArch64 JIT SIMD, and validation or
crash fixes; 10.48 updates Unicode to 17.0 and fixes serialization,
substitution, JIT, integer-overflow and memory-safety issues; 10.49 fixes an
out-of-bounds write in growable JIT stacks. The new high-level APIs are not
adopted because this repository does not call PCRE2 directly. The runtime
pin is adopted solely as a hash-verified compatibility and security
dependency of the cppcheck subprocess.

## Follow-up bundled npm dependency evaluation: tar 7.5.24 and http-cache-semantics 4.3.0

The node-tar 7.x/8.x changelog and migration notes were reviewed before
selecting the patch line. tar 8 is a deliberate API rewrite: it removes
callbacks and Node.js streams, makes commands promise/web-stream based, and
removes the stream-shaped `Pack`/`Unpack`/`Parser` API that npm and pacote
still use. Replacing npm's vendored tar with 8.x is therefore not a safe
in-place dependency update. tar 7.5.24 is the latest compatible 7.x release;
its patch line carries the available tar security fixes while retaining the
same dependency ranges as the vendored copies. The remaining advisories whose
only fixed line is tar 8.x stay time-boxed in `.trivyignore` until npm,
nodejs-wheel, or code-server migrates to a compatible fixed bundle.

The http-cache-semantics 4.2.0 -> 4.3.0 package diff was reviewed. It fixes
Vary matching (including `*` inside a list and missing-header comparison) and
exposes the cached response status in the evaluation result. The Vary fix is
security-relevant cache correctness; the status accessor is not adopted
directly because this repository does not call the package. Both tarballs are
sha256-pinned and patched only into npm's vendored trees.

## Follow-up Espressif platform evaluation: espressif32 7.1.3 -> 9.0.0

The complete PlatformIO espressif32 v8.0.0 and v9.0.0 release notes, the
ESP-IDF v6.1.1 release notes, the Arduino-ESP32 4.0.0 changelog, and the
esptool v5.4.0 notes were reviewed before adoption. v8.0.0 adds boards,
Arduino 3.3.12, prebuilt esptool 5.4 binaries, and removes the deprecated
upstream-Arduino fallback. v9.0.0 adds Arduino 4.0.0, ESP-IDF 6.1.1,
initial C5/H2 support, and Python 3.15 support. ESP-IDF 6.1.1 is a bugfix
release; its plain-HTTP OTA rejection, supplicant security ports, HTTP
request-smuggling fix, cache/boot fixes, and peripheral bugfixes are
consumed automatically. The HTTPD body-limit Kconfig, BLE Audio/ISO API
changes, key-manager removal, new ISP/LCD features, and Arduino network,
USB, OTA, hash, timer, and board features are not adopted because this
repository's only Espressif example uses the ESP-IDF GPIO/LEDC/FreeRTOS
APIs rather than those subsystems. Arduino-ESP32 is installed as part of
the platform but is not a supported framework in the examples.

The migration has two breaking packaging/CLI changes that are adopted:
PlatformIO now resolves the prebuilt `tool-esptool` executable instead of
the Python `tool-esptoolpy` package, and esptool v5 uses the hyphenated
`merge-bin` command, and `--fill-flash-size` is deprecated in favor of
`--pad-to-size`. `merge_flash.py` was migrated accordingly. The
platform pin is exported once by the tools image as
`ESPRESSIF32_PLATFORM`; the example's `platformio.ini` resolves
`${sysenv.ESPRESSIF32_PLATFORM}` instead of duplicating the literal, the
deterministic pin gate resolves the same system-environment indirection
before requiring an exact `name@x.y.z` pin, and the launcher injects the
image's `firmware.espressif32.platform` label so previously locked images
select the platform generation they actually warmed.
