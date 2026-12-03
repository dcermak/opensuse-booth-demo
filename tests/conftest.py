"""Shared pytest fixtures for booth configuration and asset files."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from booth.config import BoothConfig, load_config


@pytest.fixture
def booth_assets(tmp_path: Path) -> dict[str, Path]:
    """Create dummy booth teaser, icon, screenshot, and qcow2 files in tmp_path."""
    files = {
        "teaser": tmp_path / "teaser.png",
        "icon_tw": tmp_path / "tw.svg",
        "icon_kalpa": tmp_path / "kalpa.svg",
        "img_gnome": tmp_path / "tw-gnome.qcow2",
        "img_kde": tmp_path / "tw-kde.qcow2",
        "img_kalpa": tmp_path / "kalpa.qcow2",
        "shot_gnome": tmp_path / "tw-gnome.png",
        "shot_kde": tmp_path / "tw-kde.png",
        "shot_kalpa": tmp_path / "kalpa.png",
    }
    for path in files.values():
        path.write_bytes(b"fixture-bytes")
    return files


@pytest.fixture
def write_distros_toml(
    tmp_path: Path, booth_assets: dict[str, Path]
) -> Callable[[str], Path]:
    """Return a factory writing a valid distros.toml with an optional [vm] block."""

    def _write(vm_block: str = "") -> Path:
        cfg_path = tmp_path / "distros.toml"
        cfg_path.write_text(
            f"""
[display]
teaser_image = "{booth_assets["teaser"]}"

[guest]
locale = "de_DE.UTF-8"
keymap = "de"
{vm_block}
[[distro]]
id = "tumbleweed"
name = "Tumbleweed"
subtitle = "Rolling release."
icon = "{booth_assets["icon_tw"]}"

  [[distro.flavor]]
  id = "tumbleweed-gnome"
  name = "GNOME"
  image = "{booth_assets["img_gnome"]}"
  screenshot = "{booth_assets["shot_gnome"]}"
  bullets = ["Always up to date", "Modern GNOME"]

  [[distro.flavor]]
  id = "tumbleweed-kde"
  name = "KDE Plasma"
  image = "{booth_assets["img_kde"]}"
  screenshot = "{booth_assets["shot_kde"]}"
  bullets = ["Plasma 6"]

[[distro]]
id = "kalpa"
name = "Kalpa"
subtitle = "Immutable desktop."
icon = "{booth_assets["icon_kalpa"]}"

  [[distro.flavor]]
  id = "kalpa"
  name = "KDE Plasma"
  image = "{booth_assets["img_kalpa"]}"
  screenshot = "{booth_assets["shot_kalpa"]}"
  bullets = ["Read-only root", "Flatpak-first", "Atomic updates"]
""",
            encoding="utf-8",
        )
        return cfg_path

    return _write


@pytest.fixture
def booth_config(write_distros_toml: Callable[[str], Path]) -> BoothConfig:
    """Load a valid default BoothConfig backed by dummy tmp_path assets."""
    return load_config(write_distros_toml(""))
