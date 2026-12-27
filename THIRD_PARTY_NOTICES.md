# Third-Party Notices

`firmware-agent` is licensed under the BSD 3-Clause License (see
`LICENSE`). The `firmware-tools` image and the development environment
install or invoke the components below. All are unmodified executables
or package-manager installs run as subprocesses; none is import-linked
into `firmware` (ADR-0004).

| Component | Version pin | License | Use |
|---|---|---|---|
| Ubuntu 26.04 | `ubuntu:26.04@sha256:da6fc2be…` | various | Base image |
| uv | `ghcr.io/astral-sh/uv:0.14.0` | Apache-2.0 / MIT | Python and package manager |
| CPython | 3.14.x via uv | PSF-2.0 | Runtime |
| GNU Arm Embedded GCC, binutils, newlib | Ubuntu GCC 14.2.1 (`15:14.2.rel1-1`), binutils `2.45.50.20251209-1ubuntu1+23build1`, newlib `4.6.0.20260123-1` | GPL-3.0 with GCC Runtime Library Exception; newlib: BSD-style | ARM builds |
| GNU Make, CMake, Ninja | Ubuntu Make 4.4.1, CMake 4.2.3, Ninja 1.13.2 | GPL-3.0 / BSD-3-Clause / Apache-2.0 | Build backends |
| GCC, gcov, glibc headers (`gcc`, `libc6-dev`) | Ubuntu 26.04 packages | GPL-3.0 with GCC Runtime Library Exception / LGPL-2.1 | Host unit tests and coverage (`fw.unit_coverage`) |
| GDB (`gdb-multiarch`) | Ubuntu 17.1 | GPL-3.0 | ARM debugging |
| QEMU (`qemu-system-arm`) | Ubuntu 10.2.1 | GPL-2.0 | ARM simulation |
| Cppcheck | Debian sid `cppcheck_2.23.0-1_amd64.deb`, sha256 `11dec2f04cd94ff7e7cbaa09d16ac99ef1d3952fbebc3452d606dfdfc2287700` | GPL-3.0 | Static analysis |
| PCRE2 runtime | Debian sid `libpcre2-8-0_10.49-1_amd64.deb`, sha256 `854da48a72f55b3f6f20389b58a3e94bddd06dc02b2a9fadd006ccd0048d14ab` | BSD-3-Clause | Cppcheck runtime dependency (Ubuntu 26.04 ships only 10.46; Cppcheck 2.23 requires 10.47+) |
| PlatformIO Core | `6.2.0` (pip) | Apache-2.0 | ESP-IDF builds |
| PlatformIO `espressif32` platform, ESP-IDF, Xtensa toolchain, esptool, `xtensa-esp-elf-gdb` | `espressif32@9.0.0` (ESP-IDF 6.1.1; toolchain 15.2.0+20251204; prebuilt esptool 5.4) | Apache-2.0 (platform, ESP-IDF, esptool: GPL-2.0), GPL-3.0 (GCC, GDB) | ESP32-S3 builds and debugging |
| Espressif QEMU (`qemu-system-xtensa`) | release `esp-develop-9.2.2-20261109`, asset `qemu-xtensa-softmmu-esp_develop_9.2.2_20261109-x86_64-linux-gnu.tar.xz`, sha256 `fbc3bffa9fa71192847969a627a584aabe2e86d85bed4902a096ff06c2b8a815` | GPL-2.0-or-later | ESP32/ESP32-S3 simulation |
| pydantic | `>=2` via `uv.lock` | MIT | Contract models |
| mcp | `>=2` via `uv.lock` | MIT | MCP server |
| jsonschema | `>=4` via `uv.lock` | MIT | MCP tool input validation |
| undici | `6.29.2` tarball, sha256 `34fa0efc6d579df3d7519bdcd17ada0d9f5dfe5f655b76481a2bd5c9e43e76fb` | MIT | Patches emsdk-bundled npm |
| cross-spawn | `7.1.2` tarball, sha256 `0410553aef3843250cad63603c4d808217ac1ed9f16381879b8617696f64c101` | MIT | Patches emsdk-vendored copy (CVE-2026-137199) |
| tar | `7.5.24` tarball, sha256 `c6720e7bb10839d1bc01261741b12ec0e5f46d16f15f5e5691ce6bae561d85f6` | BlueOak-1.0.0 | Patches npm copies in emsdk |
| http-cache-semantics | `4.3.0` tarball, sha256 `d75e1e6a11587954da5e2f0e2b5c4b397a16d28cc2f7bdf64e9027fc2fe593ee` | BSD-2-Clause | Patches npm copies in emsdk |
| ws | 8.23.4 (in-place swap of the emsdk-vendored copy, `WS_VERSION`/`WS_SHA256`) | MIT | Patches Emscripten's bundled runtime |
| vite | `8.3.8` tarball, sha256 `96b14ea41f889b70b1ccf74dd5861e365816fce8632c5073ce8d70c90509738b` | MIT | Patches emsdk-vendored copy (CVE-2026-140097) |
| rolldown | `1.2.19` with `@rolldown/binding-linux-x64-gnu` `1.2.19`, sha256-pinned by `ROLLDOWN_SHA256`/`ROLLDOWN_BINDING_SHA256` | MIT | Required by the patched vite closure |
| openhands-sdk / openhands-tools | `1.73.1` (sdk-check group) | MIT | Plugin-load verification |
| mruby | `4.1.1` release tarball with bundled Prism, sha256 `6cda5e4653568443f92006a0e46febd746098bd789ebac1feafa2498b953f299` | MIT | `mrbc` bytecode compiler (build-time tool) |
| mruby/c | master `2dec4802b09be1fc12f388d3c9267ffd9dc6c404`, sha256 `0860de6a2b4e8adf682e14f3e0f1df7114abdb8749be23ea39cf0133f5b16b84` | BSD-3-Clause | VM + HAL sources compiled into products (`/opt/mrubyc/REF`) |
| Zephyr RTOS (Canonical 26.04 LTS) | `zephyr-manifest@26.04.0`, zephyr fork commit `2e4ba3e7c1823597ae82edf9f9406a6cdf262873` (Launchpad, git-clone verified) | Apache-2.0 | Non-Nordic `west` builds (`/opt/zephyr`) |
| Zephyr modules | `cmsis`/`cmsis_6`/`picolibc`/`segger` + HAL modules `stm32`, `atmel`, `microchip`, `nxp`, `renesas`, `rpi_pico`, `silabs`, `ti`, `espressif` — revisions and sha256 in `docker/third_party.manifest` | Apache-2.0 and module licenses | Board support for non-Nordic Zephyr builds |
| nRF Connect SDK | `v3.4.1` (LTS) `sdk-nrf` sha256 `cc280a045b3941d10867577f02875cac52204b0494f6ccfe71490c75efa739ee` + `sdk-zephyr`/`nrfxlib`/`sdk-hal_nordic` pinned in `docker/third_party.manifest` | Nordic 5-clause / Apache-2.0 | Nordic `west` builds (`/opt/nrf`) |
| Raspberry Pi Pico SDK | `2.2.0`, sha256 `dbd8db79015aced4ef35cbaa88051b0d451775010d20202e1c7d2bee69c25b35` | BSD-3-Clause | `hal rp2040` cmake builds (`PICO_SDK_PATH`) |
| Emscripten SDK | `emscripten/emsdk:7.0.5@sha256:b65cf3fb6a6737d45401458342164e1e5a1f20b5917bc4dc6c445bae6a0f10c1` | MIT / LLVM | `hal emscripten` WASM legs + `node` runner |
| AVR GCC + avr-libc | Ubuntu 26.04 packages | GPL-3.0 / BSD-3-Clause | `hal avr` builds |
| SDCC | `4.6.0` source build, sha256 `5fd6a93e5997ce01756868fe35e441095cfb637894a80c262514a634094973b6` (Ubuntu sdcc drops `device/non-free` PIC support, so the tarball is built in a separate stage) | GPL-2.0-or-later | PIC14/PIC16 builds (pic16hv753) |
| gputils (gpasm/gplink) | Ubuntu 26.04 package | GPL-2.0-or-later | PIC assembler/linker invoked by sdcc |
| RISC-V GCC (`gcc-riscv64-unknown-elf`) | Ubuntu 26.04 packages | GPL-3.0 | `cross-compile` Zephyr legs (HiFive1, ESP32-C3, Nios V, Mi-V, MicroBlaze) |
| Ruby | Ubuntu 26.04 package | Ruby license / BSD-2-Clause | mruby `minirake` build driver |
| Node.js, device-tree-compiler, Zephyr Python deps | Ubuntu 26.04 packages | MIT / GPL-2.0 / various | `node` sim runner; Zephyr devicetree/kconfig tooling |
| pytest-cov | `7.1.0` (dev group) | MIT | Test coverage reporting |

Ubuntu package versions above are those measured in the 2026-10-01 image
rebuild; packages resolve from the repositories for the digest-pinned
Ubuntu 26.04 base.

Sources: Espressif QEMU <https://github.com/espressif/qemu>; the image
records source, release, checksum and license in
`/usr/share/doc/esp-qemu/SOURCE`. Cppcheck comes from the Debian
unstable pool via the snapshot.debian.org archive
(`pool/main/c/cppcheck/`; sources with `apt-get source cppcheck` or the
snapshot package page) and records provenance in
`/usr/share/doc/cppcheck/SOURCE`. GPL sources for Ubuntu packages are
available from the Ubuntu archive (`apt-get source <package>`).

MCU profile data is transcribed from the vendor datasheets cited in each
profile's `source` field (Raspberry Pi RP2040 Datasheet; Espressif
ESP32-S3 Series Datasheet and Technical Reference Manual).

`plugins/firmware/hooks/scripts/safety_rail.py` and
`protect_generated.py` are adapted from `VibeBB/UX-creator-agent`
(BSD-3-Clause, same copyright holder).

## Workflow security lint tools

- zizmor 1.33.1: MIT; downloaded as the pinned PyPI wheel by workflow lint and
  run unmodified against `.github/workflows`.
- actionlint 1.7.12: MIT; downloaded as the pinned release tarball by workflow
  lint and run unmodified against `.github/workflows`.
