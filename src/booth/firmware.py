"""UEFI OVMF firmware discovery via QEMU JSON firmware descriptors"""

from __future__ import annotations

import fnmatch
import json
from dataclasses import dataclass
from pathlib import Path
from typing import TypedDict

DEFAULT_FIRMWARE_DIR = Path("/usr/share/qemu/firmware")


class _FlashFile(TypedDict):
    filename: str
    format: str


# have to use the function call style, nvram-template has a hyphen and cannot be
# written as an ordinary python dict
_FlashMapping = TypedDict(
    "_FlashMapping",
    {
        "device": str,
        "mode": str,
        "executable": _FlashFile,
        "nvram-template": _FlashFile,
    },
    total=False,
)


class _FirmwareTarget(TypedDict, total=False):
    architecture: str
    machines: list[str]


_FirmwareDescriptor = TypedDict(
    "_FirmwareDescriptor",
    {
        "description": str,
        "interface-types": list[str],
        "mapping": _FlashMapping,
        "targets": list[_FirmwareTarget],
        "features": list[str],
    },
    total=False,
)


@dataclass(frozen=True)
class OvmfFirmware:
    """Resolved split UEFI flash pair for QEMU `-drive if=pflash`"""

    code_path: Path
    code_format: str
    vars_path: Path
    vars_format: str


def _supports_x86_64_q35(targets: list[_FirmwareTarget]) -> bool:
    for target in targets:
        if target.get("architecture") != "x86_64":
            continue
        for pattern in target.get("machines", ()):
            if fnmatch.fnmatch("pc-q35-9.0", pattern):
                return True
    return False


def find_ovmf_firmware(
    firmware_dir: Path = DEFAULT_FIRMWARE_DIR,
) -> OvmfFirmware:
    """Discover the first split, non-SMM, non-Secure-Boot x86_64 Q35 OVMF pair.

    We need exactly this pair to match how we launch qemu.

    OVMF file paths and formats (raw vs qcow2) vary across distros, so reading
    QEMU's firmware descriptors (``docs/interop/firmware.json``) avoids
    hardcoded paths. Example descriptor::

        {
          "interface-types": ["uefi"],
          "mapping": {
            "device": "flash",
            "mode": "split",
            "executable": {"filename": "/usr/.../OVMF_CODE.fd", "format": "raw"},
            "nvram-template": {"filename": "/usr/.../OVMF_VARS.fd", "format": "raw"}
          },
          "targets": [{"architecture": "x86_64", "machines": ["pc-q35-*"]}],
          "features": ["acpi-s3"]
        }

    """
    for path in sorted(firmware_dir.glob("*.json")):
        with path.open(encoding="utf-8") as fh:
            desc: _FirmwareDescriptor = json.load(fh)
        mapping = desc.get("mapping", {})
        feats = set(desc.get("features", ()))
        targets = desc.get("targets", [])

        # Per QEMU's firmware schema, omitted mapping.mode defaults to "split".
        exe = mapping.get("executable")
        nv = mapping.get("nvram-template")
        is_split_flash = (
            mapping.get("device") == "flash"
            and mapping.get("mode", "split") == "split"
            and exe is not None
            and nv is not None
        )
        is_plain_uefi = "requires-smm" not in feats and "secure-boot" not in feats
        if not (is_split_flash and is_plain_uefi and _supports_x86_64_q35(targets)):
            continue
        assert exe is not None and nv is not None

        code_path = Path(exe["filename"])
        vars_path = Path(nv["filename"])
        if code_path.exists() and vars_path.exists():
            return OvmfFirmware(
                code_path=code_path,
                code_format=str(exe["format"]),
                vars_path=vars_path,
                vars_format=str(nv["format"]),
            )

    raise RuntimeError(
        "No suitable split non-SMM x86_64 OVMF firmware descriptor found in "
        f"{firmware_dir}"
    )
