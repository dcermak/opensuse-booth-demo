"""Tier 1 tests for shared QEMU OVMF firmware JSON descriptor discovery."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from booth.firmware import find_ovmf_firmware


def _write_desc(
    fw_dir: Path,
    name: str,
    *,
    code: Path,
    vars_path: Path,
    features: list[str] | None = None,
    mode: str | None = None,
    arch: str = "x86_64",
    machines: list[str] | None = None,
) -> None:
    mapping: dict[str, object] = {
        "device": "flash",
        "executable": {"filename": str(code), "format": "raw"},
        "nvram-template": {"filename": str(vars_path), "format": "raw"},
    }
    if mode is not None:
        mapping["mode"] = mode
    desc = {
        "features": features or [],
        "mapping": mapping,
        "targets": [{"architecture": arch, "machines": machines or ["pc-q35-*"]}],
    }
    (fw_dir / name).write_text(json.dumps(desc), encoding="utf-8")


def test_selects_plain_split_q35_descriptor(tmp_path: Path) -> None:
    code = tmp_path / "OVMF_CODE.fd"
    vars_p = tmp_path / "OVMF_VARS.fd"
    code.write_bytes(b"code")
    vars_p.write_bytes(b"vars")

    # Skip SMM, Secure Boot, and non-split descriptors before 50-plain.json.
    _write_desc(
        tmp_path,
        "10-smm.json",
        code=code,
        vars_path=vars_p,
        features=["requires-smm", "secure-boot"],
    )
    _write_desc(
        tmp_path,
        "20-combined.json",
        code=code,
        vars_path=vars_p,
        mode="combined",
    )
    _write_desc(
        tmp_path,
        "30-arm.json",
        code=code,
        vars_path=vars_p,
        arch="aarch64",
        machines=["virt-*"],
    )
    # Omitted mapping.mode defaults to "split" per QEMU firmware schema.
    _write_desc(tmp_path, "50-plain.json", code=code, vars_path=vars_p)

    fw = find_ovmf_firmware(tmp_path)
    assert fw.code_path == code
    assert fw.code_format == "raw"
    assert fw.vars_path == vars_p
    assert fw.vars_format == "raw"


def test_raises_when_no_matching_descriptor(tmp_path: Path) -> None:
    missing = tmp_path / "does-not-exist.fd"
    _write_desc(tmp_path, "50-plain.json", code=missing, vars_path=missing)
    with pytest.raises(RuntimeError, match="No suitable split non-SMM"):
        find_ovmf_firmware(tmp_path)
