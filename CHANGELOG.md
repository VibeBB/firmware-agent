# Changelog

## 1.2.2 — unreleased

- Update OpenHands SDK/tools to 1.65.0 and refresh locked transitive
  dependencies.

## 1.2.0

- Records move to VRP v2 (ADR-0012): hash-chained logs, grounded
  impressions with facets and claims, near-duplicate and dispute re-raise
  refusal, read receipts, insight lifecycle, blind review of
  `*.pinmap.png` / `*.fw-report.png` by the new `firmware-blind-review`
  sub-agent with reconcile/tiebreak, bard song receipts, and
  `digest`/`search`.

- Firmware contract (`<name>.fw.json`) with MCU, pin map, peripherals,
  power modes, build, static analysis and QEMU simulations.
- MCU profiles: RP2040, ESP32-S3.
- Gates: contract, pin functions, circuit netlist match, power modes,
  pin header, build (make/CMake/PlatformIO), flash/RAM budget, cppcheck,
  QEMU simulation (ARM, Espressif).
- Advisory GDB debugging on QEMU.
- Circuit interchange (`circuit_firmware_connectivity`, `firmware_pinmap`)
  and sibling change requests (`fw_request`).
- OpenHands plugin: 3 agents, 6 commands, 6 skills, 4 hooks, MCP server.
- firmware-tools image and examples (smart-kettle RP2040, desk-lamp ESP32-S3).
- Updated SDK verification pins, uv, and the ESP32-S3 toolchain; normalized
  flash-image post-build arguments for PlatformIO 7.1.3.
- Added bounded cppcheck version probing and a development-only pytest-cov
  coverage gate.
- Optional `unit_tests` contract block and gate `fw.unit_coverage`: host
  C unit tests of product code with gcov line (C0) and branch (C1) floors.
- Published firmware-tools to GHCR with digest-lock and plugin-local pin updates.
