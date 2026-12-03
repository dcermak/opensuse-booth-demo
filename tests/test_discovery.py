"""Tier 1 tests for EDID, TV mode capping, hardware.json, and input classification."""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import cast

import pytest

from booth.discovery import (
    DiscoveryError,
    SavedHardwareData,
    SysfsDeviceKey,
    SysfsPhysicalLocation,
    build_saved_hardware,
    classify_inputs,
    load_saved_hardware,
    match_saved_hardware,
    parse_edid_area,
    pick_representative_mouse,
    read_sysfs_physical_devices,
    resolve_outputs_by_edid,
    suggest_new_tv_mode,
    unique_ids,
    write_saved_hardware,
)
from booth.sway import SwayInput, SwayOutput

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures" / "hardware"


def _load_outputs() -> list[SwayOutput]:
    raw = (FIXTURES_DIR / "outputs.json").read_text(encoding="utf-8")
    return cast(list[SwayOutput], json.loads(raw))


def _load_inputs() -> list[SwayInput]:
    raw = (FIXTURES_DIR / "inputs.json").read_text(encoding="utf-8")
    return cast(list[SwayInput], json.loads(raw))


def _make_edid(width_cm: int, height_cm: int, length: int = 256) -> bytes:
    buf = bytearray(length)
    buf[21] = width_cm
    buf[22] = height_cm
    return bytes(buf)


def _parse_captured_edid_dims() -> dict[str, tuple[int, int]]:
    dims: dict[str, tuple[int, int]] = {}
    for line in (FIXTURES_DIR / "edid.txt").read_text(encoding="utf-8").splitlines():
        m = re.match(r"/sys/class/drm/card\d+-(.+)/edid: (\d+)cm x (\d+)cm", line)
        if m:
            dims[m.group(1)] = (int(m.group(2)), int(m.group(3)))
    return dims


def test_edid_captured_touchscreen_zero_cm_is_ambiguous() -> None:
    outputs = _load_outputs()
    dims = _parse_captured_edid_dims()
    assert dims["DP-3"] == (0, 0)
    assert dims["HDMI-A-2"] == (63, 36)

    def area_fn(name: str) -> int | None:
        w, h = dims.get(name, (0, 0))
        return parse_edid_area(_make_edid(w, h))

    assert parse_edid_area(_make_edid(0, 0)) is None
    assert parse_edid_area(b"short") is None
    assert resolve_outputs_by_edid(outputs, edid_area_fn=area_fn) is None


def test_edid_resolves_smaller_touch_and_larger_tv() -> None:
    outputs = _load_outputs()
    areas: dict[str, int | None] = {
        "DP-3": parse_edid_area(_make_edid(34, 19)),
        "HDMI-A-2": parse_edid_area(_make_edid(63, 36)),
    }
    assert resolve_outputs_by_edid(outputs, edid_area_fn=areas.__getitem__) == (
        "DP-3",
        "HDMI-A-2",
    )


def test_tv_mode_cap_on_captured_4k_samsung() -> None:
    outputs = _load_outputs()
    tv = copy.deepcopy(next(o for o in outputs if o["name"] == "HDMI-A-2"))

    # As captured (already capped to 1920x1080): idempotent no-op.
    assert suggest_new_tv_mode(tv) is None

    # Before capping (startup native 3840x2160): caps to 1920x1080.
    tv["current_mode"] = {"width": 3840, "height": 2160, "refresh": 60000}
    assert suggest_new_tv_mode(tv) == (1920, 1080)


def test_tv_mode_cap_prefers_native_aspect_and_falls_back() -> None:
    out_16_10: SwayOutput = {
        "name": "HDMI-A-1",
        "current_mode": {"width": 2560, "height": 1600, "refresh": 60000},
        "modes": [
            {"width": 2560, "height": 1600, "refresh": 60000},
            {"width": 1920, "height": 1200, "refresh": 60000},
            {"width": 1920, "height": 1080, "refresh": 60000},
        ],
    }
    assert suggest_new_tv_mode(out_16_10) == (1920, 1200)

    out_fallback: SwayOutput = {
        "name": "HDMI-A-1",
        "current_mode": {"width": 3440, "height": 1440, "refresh": 60000},
        "modes": [
            {"width": 3440, "height": 1440, "refresh": 60000},
            {"width": 1920, "height": 1080, "refresh": 60000},
            {"width": 1280, "height": 720, "refresh": 60000},
        ],
    }
    assert suggest_new_tv_mode(out_fallback) == (1920, 1080)


def test_saved_hardware_roundtrip_and_connector_fallback(tmp_path: Path) -> None:
    outputs = _load_outputs()
    inputs = _load_inputs()
    state_path = tmp_path / "hardware.json"

    saved_data = build_saved_hardware(
        outputs,
        "DP-3",
        "HDMI-A-2",
        "1133:16502:Logitech_K540/K545",
        "1133:16469:Logitech_Wireless_Mouse",
    )
    write_saved_hardware(state_path, saved_data)
    loaded = load_saved_hardware(state_path, outputs, inputs)
    assert loaded is not None
    assert (loaded.touch_output, loaded.tv_output) == ("DP-3", "HDMI-A-2")

    # Connector rename still matches by make/model/serial.
    renamed = copy.deepcopy(outputs)
    renamed[0]["name"] = "DP-9"
    renamed[1]["name"] = "HDMI-A-9"
    matched = match_saved_hardware(saved_data, renamed, inputs)
    assert matched is not None
    assert (matched.touch_output, matched.tv_output) == ("DP-9", "HDMI-A-9")

    # Identical make/model/serial falls back to connector name.
    headless_outputs: list[SwayOutput] = [
        {"name": "HEADLESS-1", "make": "Unknown", "model": "Unknown", "serial": ""},
        {"name": "HEADLESS-2", "make": "Unknown", "model": "Unknown", "serial": ""},
    ]
    headless_saved: SavedHardwareData = {
        "touch_output": {"name": "HEADLESS-1"},
        "tv_output": {"name": "HEADLESS-2"},
    }
    matched_headless = match_saved_hardware(headless_saved, headless_outputs, [])
    assert matched_headless is not None
    assert (matched_headless.touch_output, matched_headless.tv_output) == (
        "HEADLESS-1",
        "HEADLESS-2",
    )

    # Missing saved keyboard invalidates saved choice.
    assert match_saved_hardware(saved_data, outputs, []) is None


def test_classify_captured_inputs_collapses_single_physical_uhk() -> None:
    inputs = _load_inputs()
    # UHK 60 v1 exposes 3 keyboard interfaces on one physical device.
    uhk_key = SysfsDeviceKey(
        vendor=7504, product=24866, name="Ultimate Gadget Laboratories UHK 60 v1"
    )
    one_physical = {
        uhk_key: {
            SysfsPhysicalLocation(phys_base="usb-0000:00:14.0-2", uniq="uhk-serial-1")
        }
    }

    result = classify_inputs(inputs, sysfs_devices_fn=lambda: one_physical)
    assert unique_ids(result.touch_devs) == [
        "1111:2073:Silicon_Integrated_System_Co._SiS_HID_Touch_Controller"
    ]
    # 4 non-ACPI non-touch groups present -> ambiguous, must prompt.
    assert result.audience_vps is None

    # Saved keyboard + mouse resolves unambiguously to those two groups.
    saved_res = classify_inputs(
        inputs,
        saved_keyboard="1133:16502:Logitech_K540/K545",
        saved_mouse="1133:16469:Logitech_Wireless_Mouse",
        sysfs_devices_fn=lambda: one_physical,
    )
    assert saved_res.audience_vps == {(1133, 16502), (1133, 16469)}


def test_classify_rejects_two_physical_identical_keyboards(tmp_path: Path) -> None:
    inputs = _load_inputs()
    for idx, port in enumerate(
        ("usb-0000:00:14.0-1/input0", "usb-0000:00:14.0-2/input0")
    ):
        dev = tmp_path / f"input{idx}"
        (dev / "id").mkdir(parents=True)
        (dev / "id" / "vendor").write_text("1d50\n", encoding="utf-8")  # 7504
        (dev / "id" / "product").write_text("6122\n", encoding="utf-8")  # 24866
        (dev / "name").write_text(
            "Ultimate Gadget Laboratories UHK 60 v1\n", encoding="utf-8"
        )
        (dev / "phys").write_text(f"{port}\n", encoding="utf-8")
        (dev / "uniq").write_text("\n", encoding="utf-8")

    with pytest.raises(DiscoveryError, match="Identical physical keyboard"):
        classify_inputs(
            inputs,
            sysfs_devices_fn=lambda: read_sysfs_physical_devices(tmp_path),
        )


def test_unambiguous_two_group_and_distinct_mouse_selection() -> None:
    inputs = _load_inputs()
    # Touchscreen + K540/K545 (kbd + companion pointer) + Wireless Mouse.
    booth_inputs = [
        d
        for d in inputs
        if d.get("vendor") in (0, 1111)
        or (d.get("vendor"), d.get("product")) in ((1133, 16502), (1133, 16469))
    ]
    res = classify_inputs(booth_inputs)
    assert res.audience_vps == {(1133, 16502), (1133, 16469)}
    # Must pick Wireless Mouse, not K540/K545's companion pointer.
    assert (
        pick_representative_mouse(res.audience, "1133:16502:Logitech_K540/K545")
        == "1133:16469:Logitech_Wireless_Mouse"
    )


def test_two_keyboard_groups_are_ambiguous() -> None:
    inputs = _load_inputs()
    # Both MX Vertical and K540/K545 expose keyboard+pointer -> 2 keyboard groups.
    two_kbd_inputs = [
        d
        for d in inputs
        if d.get("vendor") in (0, 1111)
        or (d.get("vendor"), d.get("product")) in ((1133, 16507), (1133, 16502))
    ]
    res = classify_inputs(two_kbd_inputs)
    assert res.audience_vps is None
