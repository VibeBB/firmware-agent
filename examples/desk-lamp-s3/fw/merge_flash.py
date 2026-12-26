"""PlatformIO post-build step: merge bootloader, partition table and app into
``flash.bin`` (a full 8 MB raw image) for Espressif QEMU."""

import subprocess
from pathlib import Path

Import("env")  # noqa: F821  # pyright: ignore[reportUndefinedVariable]


def merge_flash(source, target, env):
    build = Path(env.subst("$BUILD_DIR"))
    platform = env.PioPlatform()
    try:
        esptool_dir = platform.get_package_dir("tool-esptool")
    except KeyError:
        esptool_dir = None
    if esptool_dir is not None:
        command = [str(Path(esptool_dir) / "esptool")]
        merge_command = "merge-bin"
        size_option = "--pad-to-size"
    else:
        command = [
            str(env.subst("$PYTHONEXE")),
            str(Path(platform.get_package_dir("tool-esptoolpy")) / "esptool.py"),
        ]
        merge_command = "merge_bin"
        size_option = "--fill-flash-size"
    parts: list[str] = []
    for offset, image in env.get("FLASH_EXTRA_IMAGES", []):
        parts += [str(env.subst(offset)), str(env.subst(image))]
    parts += [str(env.subst("$ESP32_APP_OFFSET")), str(build / "firmware.bin")]
    subprocess.run(
        [
            *command,
            "--chip",
            "esp32s3",
            merge_command,
            size_option,
            "8MB",
            "-o",
            str(build / "flash.bin"),
            *parts,
        ],
        check=True,
    )


env.AddPostAction("$BUILD_DIR/${PROGNAME}.bin", merge_flash)  # noqa: F821  # pyright: ignore[reportUndefinedVariable]
