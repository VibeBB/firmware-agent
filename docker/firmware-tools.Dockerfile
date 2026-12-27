ARG UV_VERSION=0.14.0
ARG UV_DIGEST=sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f
# Emscripten SDK stage: digest-pinned, shared with the dashboard tools image
# so the .mrb/WASM legs use one proven toolchain. ARGs used in FROM must be
# declared before the first FROM.
ARG EMSDK_VERSION=7.0.5
ARG EMSDK_DIGEST=sha256:b65cf3fb6a6737d45401458342164e1e5a1f20b5917bc4dc6c445bae6a0f10c1
# SDCC is built from the pinned upstream source release: Debian/Ubuntu
# packages drop the PIC device files under device/non-free, so the apt
# build cannot target pic14/pic16 at all. Upstream labels the PIC ports
# "unmaintained"; the pic14 port is verified here against PIC16HV753.
ARG SDCC_VERSION=4.6.0
ARG SDCC_SHA256=5fd6a93e5997ce01756868fe35e441095cfb637894a80c262514a634094973b6
FROM ghcr.io/astral-sh/uv:${UV_VERSION}@${UV_DIGEST} AS uv
FROM emscripten/emsdk:${EMSDK_VERSION}@${EMSDK_DIGEST} AS emscripten

# SDCC toolchain stage: gputils (gpasm/gplink) backs the pic14 assembler
# and linker both when the device libraries build and when sdcc later
# compiles PIC firmware. All upstream ports are built so renamed/disabled
# configure flags across sdcc releases cannot break the image.
FROM ubuntu:26.04@sha256:a8417def3fc37c2d8cf513fe69ef871d415a45a27847779fae461c5047710edd AS sdcc
ARG SDCC_VERSION
ARG SDCC_SHA256
ARG DEBIAN_FRONTEND=noninteractive
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
COPY --chmod=0755 docker/apt-sources-fallback /usr/local/bin/
RUN apt-sources-fallback \
        ca-certificates \
        curl \
        bzip2 \
        gcc \
        g++ \
        make \
        bison \
        flex \
        gputils \
        zlib1g-dev \
        python3 \
        libboost-graph-dev \
    && rm -rf /var/lib/apt/lists/*
RUN curl --fail --location --silent --show-error \
        --retry 8 --retry-delay 20 --retry-max-time 600 --retry-all-errors \
        --output /tmp/sdcc-src.tar.bz2 \
        "https://downloads.sourceforge.net/project/sdcc/sdcc/${SDCC_VERSION}/sdcc-src-${SDCC_VERSION}.tar.bz2" \
    && echo "${SDCC_SHA256}  /tmp/sdcc-src.tar.bz2" | sha256sum --check \
    && mkdir -p /usr/src \
    && tar -xjf /tmp/sdcc-src.tar.bz2 -C /usr/src \
    && rm -f /tmp/sdcc-src.tar.bz2
WORKDIR /usr/src/sdcc-${SDCC_VERSION}
RUN ./configure --prefix=/opt/sdcc \
    && make -j"$(nproc)" \
    && make install \
    && /opt/sdcc/bin/sdcc --version | head -1
# PIC16HV753 smoke check inside the toolchain stage: compile a config word
# plus a reset loop to a .hex through gpasm/gplink.
RUN printf '%s\n' \
        '__code unsigned int __at(0x2007) config1 = 0x3fff;' \
        'int main(void) { for (;;) { } return 0; }' \
        > /tmp/pic16hv753-smoke.c \
    && /opt/sdcc/bin/sdcc -mpic14 -p16hv753 --use-non-free \
        -o /tmp/pic16hv753-smoke /tmp/pic16hv753-smoke.c \
    && test -s /tmp/pic16hv753-smoke.hex \
    && grep -q '^:02400E00FF3F' /tmp/pic16hv753-smoke.hex \
    && rm -f /tmp/pic16hv753-smoke*

# ubuntu:26.04 (resolute)
FROM ubuntu:26.04@sha256:a8417def3fc37c2d8cf513fe69ef871d415a45a27847779fae461c5047710edd

ARG DEBIAN_FRONTEND=noninteractive
ARG IMAGE_REVISION=unknown
ARG SDCC_VERSION
ARG PLATFORMIO_VERSION=6.2.0
ARG ESPRESSIF32_PLATFORM=espressif32@9.0.0
ARG ESP_QEMU_RELEASE=esp-develop-9.2.2-20261109
ARG ESP_QEMU_ASSET=qemu-xtensa-softmmu-esp_develop_9.2.2_20261109-x86_64-linux-gnu.tar.xz
ARG ESP_QEMU_SHA256=fbc3bffa9fa71192847969a627a584aabe2e86d85bed4902a096ff06c2b8a815
# cppcheck tracks Debian unstable (sid) instead of the resolute apt pin so
# the image ships the newest release; the .deb is fetched from the permanent
# snapshot.debian.org archive and verified before install. Cppcheck 2.23
# needs libpcre2 10.47 or newer, newer than resolute's 10.46, so the
# libpcre2 runtime is pinned from the same snapshot alongside cppcheck.
ARG CPPCHECK_VERSION=2.23.0-1
ARG CPPCHECK_DEB_URL=https://snapshot.debian.org/archive/debian/20261218T204649Z/pool/main/c/cppcheck/cppcheck_2.23.0-1_amd64.deb
ARG CPPCHECK_DEB_SHA256=11dec2f04cd94ff7e7cbaa09d16ac99ef1d3952fbebc3452d606dfdfc2287700
ARG PCRE2_VERSION=10.49-1
ARG PCRE2_DEB_URL=https://snapshot.debian.org/archive/debian/20261218T204649Z/pool/main/p/pcre2/libpcre2-8-0_10.49-1_amd64.deb
ARG PCRE2_DEB_SHA256=854da48a72f55b3f6f20389b58a3e94bddd06dc02b2a9fadd006ccd0048d14ab
# mruby/c capability pins: third_party.manifest pins the mrbc bytecode compiler;
# mruby/c tracks a master commit because release4.0.0 predates the AVR,
# ESP32 and RP2040 HALs and the feature-off macros the gates need.
ARG MRUBYC_REF=2dec4802b09be1fc12f388d3c9267ffd9dc6c404
# Zephyr policy: non-Nordic Zephyr builds pin Canonical's Zephyr 26.04
# LTS distribution — the Canonical-maintained fork of upstream Zephyr 4.4
# hosted on Launchpad (zephyr-manifest@26.04.0, zephyr @ 2e4ba3e7). Its
# module revisions are identical to upstream v4.4.2, so module rows stay
# sha256-pinned GitHub tarballs. Nordic builds pin the nRF Connect SDK
# LTS line (v3.4.1).
ARG ZEPHYR_VERSION=canonical-26.04.0
ARG NCS_VERSION=3.4.1
ARG PICO_SDK_VERSION=2.2.0

# Fail the build when the left side of a verification pipe (curl|sha256sum)
# breaks instead of silently passing the right side.
SHELL ["/bin/bash", "-o", "pipefail", "-c"]

ENV DEBIAN_FRONTEND=noninteractive
ENV UV_PYTHON_INSTALL_DIR=/opt/uv-python
ENV PLATFORMIO_CORE_DIR=/opt/platformio
ENV PLATFORMIO_SETTING_ENABLE_TELEMETRY=no
ENV PLATFORMIO_SETTING_CHECK_PLATFORMIO_INTERVAL=0
ENV PLATFORMIO_SETTING_CHECK_PRUNE_SYSTEM_THRESHOLD=0
ENV ESPRESSIF32_PLATFORM=${ESPRESSIF32_PLATFORM}
ENV PATH="/opt/firmware/.venv/bin:/opt/esp-qemu/bin:/opt/platformio/packages/tool-xtensa-esp-elf-gdb/bin:/opt/pio/bin:/opt/mruby/bin:/opt/sdcc/bin:/opt/emsdk:/opt/emsdk/upstream/emscripten:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
ENV PYTHONPYCACHEPREFIX=/tmp/firmware-pycache
ENV FW_MRUBYC_DIR=/opt/mrubyc \
    PICO_SDK_PATH=/opt/pico-sdk \
    EMSDK=/opt/emsdk \
    EM_CONFIG=/opt/emsdk/.emscripten

LABEL org.opencontainers.image.source="https://github.com/VibeBB/firmware-agent" \
      org.opencontainers.image.licenses="BSD-3-Clause" \
      org.opencontainers.image.revision="${IMAGE_REVISION}" \
      firmware.platformio.version="${PLATFORMIO_VERSION}" \
      firmware.espressif32.platform="${ESPRESSIF32_PLATFORM}" \
      firmware.esp-qemu.release="${ESP_QEMU_RELEASE}" \
      firmware.cppcheck.version="${CPPCHECK_VERSION}" \
      firmware.sdcc.version="${SDCC_VERSION}"

COPY --from=uv /uv /uvx /usr/local/bin/
COPY --chmod=0755 docker/apt-sources-fallback /usr/local/bin/

# GPL-licensed tools (GCC, GDB, QEMU, Cppcheck) are installed as separate
# executables and only ever invoked as subprocesses.
# archive.ubuntu.com's port-80 front end has repeated outages (2026-08/09/10);
# apt-sources-fallback swaps the deb822 sources to Canonical's EC2 mirror
# whenever the resolute indexes or package downloads fail to land.
RUN apt-sources-fallback \
        ca-certificates \
        curl \
        git \
        make \
        cmake \
        ninja-build \
        xz-utils \
        gcc \
        libc6-dev \
        gcc-arm-none-eabi \
        libnewlib-arm-none-eabi \
        binutils-arm-none-eabi \
        gdb-multiarch \
        qemu-system-arm \
        libpixman-1-0 \
        libgcrypt20 \
        libsdl2-2.0-0 \
        libslirp0 \
        libglib2.0-0t64 \
        zlib1g \
        gcc-avr \
        avr-libc \
        gcc-riscv64-unknown-elf \
        gputils \
        device-tree-compiler \
        nodejs \
        ruby \
        python3-pyelftools \
        python3-yaml \
        python3-kconfiglib \
        python3-jinja2 \
        python3-packaging \
        python3-jsonschema \
    # Apply every Debian/Ubuntu security fix published after the pinned
    # base digest so the publish Trivy gate cannot trip on fixable
    # findings (apt always pulls the latest published fix).
    && apt-get -o Acquire::Retries=5 -o Acquire::http::Timeout=30 -o Acquire::https::Timeout=30 upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/*

# SDCC + gputils: the pic14 backend invokes gpasm/gplink at compile time,
# so the assembler package must ship in the runtime image, not just the
# build stage.
COPY --from=sdcc /opt/sdcc /opt/sdcc

# Espressif QEMU (esp32 / esp32s3 machines), GPL-2.0, checksum-pinned.
RUN curl --fail --location --silent --show-error \
        --retry 8 --retry-delay 20 --retry-max-time 600 --retry-all-errors \
        --output /tmp/esp-qemu.tar.xz \
        "https://github.com/espressif/qemu/releases/download/${ESP_QEMU_RELEASE}/${ESP_QEMU_ASSET}" \
    && echo "${ESP_QEMU_SHA256}  /tmp/esp-qemu.tar.xz" | sha256sum --check \
    && mkdir -p /opt/esp-qemu \
    && tar -xJf /tmp/esp-qemu.tar.xz -C /opt/esp-qemu --strip-components=1 \
    && rm -f /tmp/esp-qemu.tar.xz \
    && qemu-system-xtensa -M help | grep -q '^esp32s3 ' \
    && mkdir -p /usr/share/doc/esp-qemu \
    && printf '%s\n' \
        "source=https://github.com/espressif/qemu" \
        "release=${ESP_QEMU_RELEASE}" \
        "sha256=${ESP_QEMU_SHA256}" \
        "license=GPL-2.0-or-later" \
        > /usr/share/doc/esp-qemu/SOURCE

WORKDIR /opt/firmware
COPY pyproject.toml uv.lock .python-version README.md LICENSE ./
COPY src ./src
RUN uv python install 3.14 \
    && uv venv /opt/pio --python 3.12 \
    && uv pip install --python /opt/pio "platformio==${PLATFORMIO_VERSION}" \
    && uv sync --locked --no-dev --no-group sdk-check \
    && python -m firmware --help >/dev/null

# Warm the pinned Espressif platform, ESP-IDF, toolchain, and gdb so gates run
# with --network none; the warm-up build doubles as a smoke test.
COPY examples/desk-lamp-s3/fw /tmp/warm/fw
RUN pio pkg install -g --platform "${ESPRESSIF32_PLATFORM}" \
    && pio run -d /tmp/warm/fw -e esp32s3 \
    && test -s /tmp/warm/fw/.pio/build/esp32s3/flash.bin \
    && rm -rf /tmp/warm /opt/platformio/.cache \
    && chmod -R a+rwX /opt/platformio

# mruby/c toolchain: fetch-pins.sh verifies every sha256 in
# third_party.manifest, then unpacks the source trees into the Zephyr,
# nRF Connect SDK, mruby/c, and Pico SDK roots. BSD/MIT licensed sources.
COPY docker/fetch-pins.sh docker/third_party.manifest /tmp/pins/
RUN bash /tmp/pins/fetch-pins.sh /tmp/pins/third_party.manifest \
    && mkdir -p /opt/mruby/bin
WORKDIR /opt/mruby-src
RUN ruby ./minirake -j"$(nproc)" \
    && cp build/host/bin/mrbc /opt/mruby/bin/mrbc \
    && PATH=/opt/mruby/bin:$PATH CFLAGS="-DMRBC_SUPPORT_OP_EXT=1" make -C /opt/mrubyc
WORKDIR /
RUN rm -rf /opt/mruby-src /tmp/pins \
    && printf '%s\n' "${MRUBYC_REF}" > /opt/mrubyc/REF \
    && printf '%s\n' "${ZEPHYR_VERSION}" > /opt/zephyr/ZEPHYR_VERSION \
    && printf '%s\n' "${NCS_VERSION}" > /opt/nrf/NCS_VERSION

# NCS's version.cmake rules declare ninja DEPENDS on <repo>/.git/index for
# ncs_commit.h / zephyr_commit.h. Tarball trees have no .git, so the dep
# collapses to the literal path "/index" and ninja fails. Bare `git init`
# gives the dependency a real file; `git rev-parse HEAD` simply prints a
# status line and the generated header carries an empty commit.
RUN git init /opt/nrf/nrf && touch /opt/nrf/nrf/.git/index \
    && git init /opt/nrf/zephyr && touch /opt/nrf/zephyr/.git/index \
    && git config --system --add safe.directory '*'

# Zephyr build system needs pyyaml (list_boards), pyelftools (gen_isr_tables)
# and packaging on whichever interpreter CMake resolves — the project venv is
# first on PATH. west pulls pyyaml/pykwalify/colorama transitively.
RUN uv pip install --python /opt/firmware/.venv \
        "west==1.5.0" "pyelftools==0.32" "packaging==25.0" \
    && python -c "import yaml, elftools, packaging, west"

# Emscripten SDK: reuse the digest-pinned stage so dashboard/firmware share
# the exact emcc + node pair.
COPY --from=emscripten /emsdk /opt/emsdk
RUN test -x /opt/emsdk/upstream/emscripten/emcc \
    && node --version \
    && emcc --version | head -1

# The pinned emsdk stage vendors vite 8.3.5; the CVE-2026-140097 fixed
# package is patched in place below. Its bundled npm
# 11.17.0 still vendors undici 6.26.0 (CVE-2026-109383,
# CVE-2026-109869, CVE-2026-87018); patched in place via a
# sha256-verified tarball swap — and fail the build if a landed
# version is still vulnerable.
ARG UNDICI_VERSION=6.29.2
# sha256 of https://registry.npmjs.org/undici/-/undici-6.29.2.tgz
ARG UNDICI_SHA256=34fa0efc6d579df3d7519bdcd17ada0d9f5dfe5f655b76481a2bd5c9e43e76fb
# Emscripten tooling in the emsdk stage vendors cross-spawn 7.0.6
# (CVE-2026-137199); patched in place below from a sha256-verified registry
# tarball until the emsdk stage rebases onto a fixed version.
ARG CROSS_SPAWN_VERSION=7.1.2
# sha256 of https://registry.npmjs.org/cross-spawn/-/cross-spawn-7.1.2.tgz
ARG CROSS_SPAWN_SHA256=0410553aef3843250cad63603c4d808217ac1ed9f16381879b8617696f64c101
# npm's vendored tar 7.x line remains ABI/API-compatible with the npm trees
# here; tar 8 removes the callback/Node-stream API npm and pacote use.
ARG TAR_VERSION=7.5.24
# sha256 of https://registry.npmjs.org/tar/-/tar-7.5.24.tgz
ARG TAR_SHA256=c6720e7bb10839d1bc01261741b12ec0e5f46d16f15f5e5691ce6bae561d85f6
ARG HTTP_CACHE_SEMANTICS_VERSION=4.3.0
# sha256 of https://registry.npmjs.org/http-cache-semantics/-/http-cache-semantics-4.3.0.tgz
ARG HTTP_CACHE_SEMANTICS_SHA256=d75e1e6a11587954da5e2f0e2b5c4b397a16d28cc2f7bdf64e9027fc2fe593ee
ARG WS_VERSION=8.23.4
ARG WS_SHA256=59990f8b4b3109a7ad3ce00796bf5bfc59a87e2897e9d104b799e0517339ac76
# The emsdk stage still vendors vite 8.3.5 (CVE-2026-140097). Patch vite and
# the rolldown package/binding it requires in place from sha256-verified
# registry tarballs until the emsdk stage rebases.
ARG VITE_VERSION=8.3.8
ARG VITE_SHA256=96b14ea41f889b70b1ccf74dd5861e365816fce8632c5073ce8d70c90509738b
ARG ROLLDOWN_VERSION=1.2.19
ARG ROLLDOWN_SHA256=f9a8f5065c938c361c9cc5cabc8da4e378fdd13d36bd63c56892a0fa2da9d43c
ARG ROLLDOWN_BINDING_SHA256=0e190f8d423a92ec707b65712372556f6740db159491e2df1da89d012f71d83e
RUN for npm_root in /opt/emsdk/node/*/lib/node_modules/npm/node_modules; do \
        test -d "$npm_root/undici" \
        && curl --fail --location --silent --show-error \
            --retry 8 --retry-delay 20 --retry-max-time 600 --retry-all-errors \
            --output /tmp/undici.tgz \
            "https://registry.npmjs.org/undici/-/undici-${UNDICI_VERSION}.tgz" \
        && echo "${UNDICI_SHA256}  /tmp/undici.tgz" | sha256sum --check \
        && rm -rf "${npm_root}/undici" \
        && mkdir -p "${npm_root}/undici" \
        && tar -xzf /tmp/undici.tgz -C "${npm_root}/undici" --strip-components=1 \
        && rm -f /tmp/undici.tgz \
        && grep -F "\"version\": \"${UNDICI_VERSION}\"" "${npm_root}/undici/package.json"; \
    done \
    && curl --fail --location --silent --show-error \
        --retry 8 --retry-delay 20 --retry-max-time 600 --retry-all-errors \
        --output /tmp/cross-spawn.tgz \
        "https://registry.npmjs.org/cross-spawn/-/cross-spawn-${CROSS_SPAWN_VERSION}.tgz" \
    && echo "${CROSS_SPAWN_SHA256}  /tmp/cross-spawn.tgz" | sha256sum --check \
    && find /opt/emsdk -type d -name cross-spawn > /tmp/cross-spawn.list \
    && test -s /tmp/cross-spawn.list \
    && failed=0 \
    && while IFS= read -r target; do \
        rm -rf "${target}" \
        && mkdir -p "${target}" \
        && tar -xzf /tmp/cross-spawn.tgz -C "${target}" --strip-components=1 \
        && grep -F "\"version\": \"${CROSS_SPAWN_VERSION}\"" "${target}/package.json" \
        || failed=1; \
    done < /tmp/cross-spawn.list \
    && test "${failed}" -eq 0 \
    && rm -f /tmp/cross-spawn.tgz /tmp/cross-spawn.list \
    && curl --fail --location --silent --show-error \
        --retry 8 --retry-delay 20 --retry-max-time 600 --retry-all-errors \
        --output /tmp/node-tar.tgz "https://registry.npmjs.org/tar/-/tar-${TAR_VERSION}.tgz" \
    && echo "${TAR_SHA256}  /tmp/node-tar.tgz" | sha256sum --check \
    && find /opt/emsdk -type d -path '*/npm/node_modules/tar' > /tmp/node-tar.list \
    && test -s /tmp/node-tar.list \
    && failed=0 \
    && while IFS= read -r target; do \
        rm -rf "${target}" \
        && mkdir -p "${target}" \
        && tar -xzf /tmp/node-tar.tgz -C "${target}" --strip-components=1 \
        && grep -F "\"version\": \"${TAR_VERSION}\"" "${target}/package.json" \
        || failed=1; \
    done < /tmp/node-tar.list \
    && test "${failed}" -eq 0 \
    && rm -f /tmp/node-tar.tgz /tmp/node-tar.list \
    && curl --fail --location --silent --show-error \
        --retry 8 --retry-delay 20 --retry-max-time 600 --retry-all-errors \
        --output /tmp/http-cache-semantics.tgz \
        "https://registry.npmjs.org/http-cache-semantics/-/http-cache-semantics-${HTTP_CACHE_SEMANTICS_VERSION}.tgz" \
    && echo "${HTTP_CACHE_SEMANTICS_SHA256}  /tmp/http-cache-semantics.tgz" | sha256sum --check \
    && find /opt/emsdk -type d -path '*/npm/node_modules/http-cache-semantics' > /tmp/http-cache-semantics.list \
    && test -s /tmp/http-cache-semantics.list \
    && failed=0 \
    && while IFS= read -r target; do \
        rm -rf "${target}" \
        && mkdir -p "${target}" \
        && tar -xzf /tmp/http-cache-semantics.tgz -C "${target}" --strip-components=1 \
        && grep -F "\"version\": \"${HTTP_CACHE_SEMANTICS_VERSION}\"" "${target}/package.json" \
        || failed=1; \
    done < /tmp/http-cache-semantics.list \
    && test "${failed}" -eq 0 \
    && rm -f /tmp/http-cache-semantics.tgz /tmp/http-cache-semantics.list \
    && curl --fail --location --silent --show-error \
        --retry 8 --retry-delay 20 --retry-max-time 600 --retry-all-errors \
        --output /tmp/ws.tgz "https://registry.npmjs.org/ws/-/ws-${WS_VERSION}.tgz" \
    && echo "${WS_SHA256}  /tmp/ws.tgz" | sha256sum --check \
    && target=/opt/emsdk/upstream/emscripten/node_modules/ws \
    && test -f "${target}/package.json" \
    && rm -rf "${target}" \
    && mkdir -p "${target}" \
    && tar -xzf /tmp/ws.tgz -C "${target}" --strip-components=1 \
    && grep -F "\"version\": \"${WS_VERSION}\"" "${target}/package.json" \
    && rm -f /tmp/ws.tgz

# vite 8.3.8 carries the CVE-2026-140097 fix and requires rolldown 1.2.19.
# Preserve vite's nested dependency closure (notably its picomatch 4.x copy)
# while replacing the sha256-verified package payloads in the vendored tree.
RUN curl --fail --location --silent --show-error \
        --retry 8 --retry-delay 20 --retry-max-time 600 --retry-all-errors \
        --output /tmp/vite.tgz "https://registry.npmjs.org/vite/-/vite-${VITE_VERSION}.tgz" \
    && curl --fail --location --silent --show-error \
        --retry 8 --retry-delay 20 --retry-max-time 600 --retry-all-errors \
        --output /tmp/rolldown.tgz "https://registry.npmjs.org/rolldown/-/rolldown-${ROLLDOWN_VERSION}.tgz" \
    && curl --fail --location --silent --show-error \
        --retry 8 --retry-delay 20 --retry-max-time 600 --retry-all-errors \
        --output /tmp/rolldown-binding.tgz "https://registry.npmjs.org/@rolldown/binding-linux-x64-gnu/-/binding-linux-x64-gnu-${ROLLDOWN_VERSION}.tgz" \
    && echo "${VITE_SHA256}  /tmp/vite.tgz" | sha256sum --check \
    && echo "${ROLLDOWN_SHA256}  /tmp/rolldown.tgz" | sha256sum --check \
    && echo "${ROLLDOWN_BINDING_SHA256}  /tmp/rolldown-binding.tgz" | sha256sum --check \
    && root=/opt/emsdk/upstream/emscripten/node_modules \
    && target="${root}/vite" \
    && test -f "${target}/package.json" \
    && if [ -d "${target}/node_modules" ]; then cp -a "${target}/node_modules" /tmp/vite-node_modules; fi \
    && rm -rf "${target}" \
    && mkdir -p "${target}" \
    && tar -xzf /tmp/vite.tgz -C "${target}" --strip-components=1 \
    && if [ -d /tmp/vite-node_modules ]; then mv /tmp/vite-node_modules "${target}/node_modules"; fi \
    && grep -F "\"version\": \"${VITE_VERSION}\"" "${target}/package.json" \
    && target="${root}/rolldown" \
    && test -f "${target}/package.json" \
    && rm -rf "${target}" \
    && mkdir -p "${target}" \
    && tar -xzf /tmp/rolldown.tgz -C "${target}" --strip-components=1 \
    && grep -F "\"version\": \"${ROLLDOWN_VERSION}\"" "${target}/package.json" \
    && target="${root}/@rolldown/binding-linux-x64-gnu" \
    && test -f "${target}/package.json" \
    && rm -rf "${target}" \
    && mkdir -p "${target}" \
    && tar -xzf /tmp/rolldown-binding.tgz -C "${target}" --strip-components=1 \
    && grep -F "\"version\": \"${ROLLDOWN_VERSION}\"" "${target}/package.json" \
    && rm -f /tmp/vite.tgz /tmp/rolldown.tgz /tmp/rolldown-binding.tgz

# cppcheck (static analysis gate tool) from the checksum-pinned Debian sid
# .deb: the sid pin reaches upstream 2.23 while the resolute apt channel is
# stuck at 2.19. GPL-3.0; runs as a subprocess only.
RUN curl --fail --location --silent --show-error \
        --retry 8 --retry-delay 20 --retry-max-time 600 --retry-all-errors \
        --output /tmp/cppcheck.deb \
        "${CPPCHECK_DEB_URL}" \
    && echo "${CPPCHECK_DEB_SHA256}  /tmp/cppcheck.deb" | sha256sum --check \
    && curl --fail --location --silent --show-error \
        --retry 8 --retry-delay 20 --retry-max-time 600 --retry-all-errors \
        --output /tmp/libpcre2.deb \
        "${PCRE2_DEB_URL}" \
    && echo "${PCRE2_DEB_SHA256}  /tmp/libpcre2.deb" | sha256sum --check \
    && apt-sources-fallback /tmp/libpcre2.deb /tmp/cppcheck.deb \
    && rm -rf /var/lib/apt/lists/* /tmp/cppcheck.deb /tmp/libpcre2.deb \
    && mkdir -p /usr/share/doc/cppcheck \
    && printf '%s\n' \
        "source=Debian unstable pool via snapshot.debian.org" \
        "version=${CPPCHECK_VERSION}" \
        "sha256=${CPPCHECK_DEB_SHA256}" \
        "libpcre2_version=${PCRE2_VERSION}" \
        "libpcre2_sha256=${PCRE2_DEB_SHA256}" \
        > /usr/share/doc/cppcheck/SOURCE

RUN arm-none-eabi-gcc --version | head -1 \
    && gcc --version | head -1 \
    && gcov --version | head -1 \
    && cppcheck --version \
    && sdcc --version | head -1 \
    && gpasm --version | head -1 \
    && qemu-system-arm --version | head -1 \
    && qemu-system-xtensa --version | head -1 \
    && avr-gcc --version | head -1 \
    && riscv64-unknown-elf-gcc --version | head -1 \
    && (mrbc -v | head -1 || true) \
    && gdb-multiarch --version | head -1 \
    && xtensa-esp32s3-elf-gdb --version | head -1 \
    && pio --version \
    && printf '%s\n' \
        '__code unsigned int __at(0x2007) config1 = 0x3fff;' \
        'int main(void) { for (;;) { } return 0; }' \
        > /tmp/pic16hv753-smoke.c \
    && sdcc -mpic14 -p16hv753 --use-non-free \
        -o /tmp/pic16hv753-smoke /tmp/pic16hv753-smoke.c \
    && test -s /tmp/pic16hv753-smoke.hex \
    && grep -q '^:02400E00FF3F' /tmp/pic16hv753-smoke.hex \
    && rm -f /tmp/pic16hv753-smoke* \
    && python -m firmware doctor

# The uv-managed CPython and the ESP-IDF helper venvs bundle pip with
# vendored copies of urllib3, msgpack, and setuptools that nothing in the
# image invokes — dependencies install via uv and the shipped venv is
# pip-less — so strip the payload instead of shipping unused vulnerable
# vendored packages. This runs after the platform warm-up because
# idf_tools bootstraps its venvs through the interpreter's ensurepip at
# build time; runtime gates never install packages (--network none).
RUN rm -rf /opt/uv-python/bin/pip* \
           /opt/uv-python/cpython-*/bin/pip* \
           /opt/uv-python/cpython-*/lib/python3.*/site-packages/pip \
           /opt/uv-python/cpython-*/lib/python3.*/site-packages/pip-*.dist-info \
           /opt/uv-python/cpython-*/lib/python3.*/ensurepip \
           /opt/pio/bin/pip* \
           /opt/pio/lib/python3.*/site-packages/pip \
           /opt/pio/lib/python3.*/site-packages/pip-*.dist-info \
           /opt/platformio/penv/bin/pip* \
           /opt/platformio/penv/lib/python3.*/site-packages/pip \
           /opt/platformio/penv/lib/python3.*/site-packages/pip-*.dist-info \
           /opt/platformio/penv/.espidf-*/bin/pip* \
           /opt/platformio/penv/.espidf-*/lib/python3.*/site-packages/pip \
           /opt/platformio/penv/.espidf-*/lib/python3.*/site-packages/pip-*.dist-info \
           /opt/platformio/penv/.espidf-*/lib/python3.*/ensurepip \
           /root/.cache/uv


# Refresh apt security fixes after the heavy dependency layers. The publish
# workflow passes a per-run cache buster so this intentionally cheap layer
# cannot reuse a stale cached apt archive state.
ARG SECURITY_UPDATE_CACHE_BUSTER=local
RUN : "${SECURITY_UPDATE_CACHE_BUSTER}" \
    && for attempt in 1 2 3 4 5; do \
        apt-get -o Acquire::Retries=5 -o Acquire::http::Timeout=30 -o Acquire::https::Timeout=30 update \
        && apt-get -o Acquire::Retries=5 -o Acquire::http::Timeout=30 -o Acquire::https::Timeout=30 upgrade -y --no-install-recommends \
        && rm -rf /var/lib/apt/lists/* \
        && break; \
        [ "$attempt" = 5 ] && exit 1; \
        echo "::warning::apt security-refresh attempt ${attempt} failed; retrying"; \
        sleep $((attempt * 30)); \
    done

# Tighten the login.defs umask to 027 (Lynis AUTH-9328): the image has no
# interactive users, so files created at runtime stay group-readable only.
RUN printf 'UMASK 027\n' >> /etc/login.defs

WORKDIR /work

# CIS Docker DS-0026: the image is a batch CLI, not a long-running service —
# mark the absence of a probe explicitly instead of leaving it undefined.
HEALTHCHECK NONE
