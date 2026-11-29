# firmware-tools image

`firmware-tools.Dockerfile` bundles every tool the gates call (see
[`THIRD_PARTY_NOTICES.md`](../THIRD_PARTY_NOTICES.md) and
[ADR-0004](../docs/adr/ADR-0004-firmware-tools-image-and-licenses.md)).
Build and smoke-test it with:

```bash
docker build -f docker/firmware-tools.Dockerfile -t firmware-tools:dev .
docker run --rm --network none firmware-tools:dev python -m firmware doctor
```

The publisher builds `ghcr.io/vibebb/firmware-tools` candidates with
commit-scoped `-tools` tags. The approved release workflow promotes the
verified digest and signs the versioned metadata. The checked-in repository
lock and plugin-local pin are not rewritten by the publisher.

The launcher accepts `FIRMWARE_TOOLS_IMAGE` as an explicit override. Otherwise,
it verifies release metadata for published installs and uses the checked-in pin
for development and eligible legacy installs. PlatformIO
packages are warmed at build time, so the CI gate and debug smoke commands run
inside the image with network access disabled. Tool versions and their probe
commands are recorded by `scripts/measure_image_tools.py`.
