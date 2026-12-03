"""Tests for booth.finalize guest probe report parsing."""

from __future__ import annotations

import json
from pathlib import Path

from booth.finalize import _parse_probe_report


def test_parse_probe_report_uses_last_valid_line(tmp_path: Path) -> None:
    report_path = tmp_path / "finalize.json"
    assert _parse_probe_report(report_path) is None

    first = {
        "mode": "finalize",
        "ok": False,
        "target": "multi-user.target",
        "session": None,
        "failed_units": ["relabel.service"],
        "locale": None,
        "keymap": None,
        "flatpak_apps": 0,
        "uptime_sec": 3.2,
    }
    second = {
        "mode": "smoke",
        "ok": True,
        "target": "graphical.target",
        "session": "demo",
        "failed_units": [],
        "locale": "de_DE.UTF-8",
        "keymap": "de",
        "flatpak_apps": 4,
        "uptime_sec": 12.5,
    }
    payload = "\n".join([json.dumps(first), "{partial-reboot-line", json.dumps(second)])
    report_path.write_text(payload + "\n", encoding="utf-8")

    parsed = _parse_probe_report(report_path)
    assert parsed is not None
    assert parsed.mode == "smoke"
    assert parsed.ok is True
    assert parsed.session == "demo"
    assert parsed.failed_units == ()
    assert parsed.locale == "de_DE.UTF-8"
    assert parsed.keymap == "de"
    assert parsed.flatpak_apps == 4
