"""Configuration loader and strict validator for /etc/booth/distros.toml."""

from __future__ import annotations

import os
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")


class ConfigError(ValueError):
    """Raised when distros.toml is invalid or references missing files."""


@dataclass(frozen=True)
class DisplayConfig:
    teaser_image: Path


@dataclass(frozen=True)
class GuestConfig:
    locale: str
    keymap: str


@dataclass(frozen=True)
class VmConfig:
    ram_mb: int = 4096
    cpus: int = 4
    gl: bool = False


@dataclass(frozen=True)
class FlavorConfig:
    id: str
    name: str
    image: Path
    screenshot: Path
    bullets: tuple[str, ...]
    distro_id: str
    distro_name: str


@dataclass(frozen=True)
class DistroConfig:
    id: str
    name: str
    subtitle: str
    icon: Path
    flavors: tuple[FlavorConfig, ...]


@dataclass(frozen=True)
class BoothConfig:
    display: DisplayConfig
    guest: GuestConfig
    vm: VmConfig
    distros: tuple[DistroConfig, ...]

    @property
    def flavors_by_id(self) -> dict[str, FlavorConfig]:
        return {f.id: f for d in self.distros for f in d.flavors}

    def flavor_display_name(self, flavor_id: str) -> str:
        """Display label for /api/status; omits flavor name when only one exists."""
        for distro in self.distros:
            for flavor in distro.flavors:
                if flavor.id == flavor_id:
                    if len(distro.flavors) == 1:
                        return distro.name
                    return f"{distro.name} {flavor.name}"
        raise KeyError(flavor_id)


def _require_section(parent: dict[str, Any], key: str, ctx: str) -> dict[str, Any]:
    val = parent.get(key)
    if not isinstance(val, dict):
        raise ConfigError(f"{ctx}: missing or invalid section [{key}]")
    return val


def _require_str(section: dict[str, Any], key: str, ctx: str) -> str:
    val = section.get(key)
    if not isinstance(val, str) or not val.strip():
        raise ConfigError(f"{ctx}.{key}: must be a non-empty string")
    return val.strip()


def _require_id(section: dict[str, Any], key: str, ctx: str) -> str:
    val = _require_str(section, key, ctx)
    if not _ID_RE.match(val):
        raise ConfigError(
            f"{ctx}.{key}: invalid id {val!r} "
            "(expected lowercase letters, digits, '-' or '_')"
        )
    return val


def _require_file(section: dict[str, Any], key: str, ctx: str, base_dir: Path) -> Path:
    raw = _require_str(section, key, ctx)
    path = Path(raw)
    if not path.is_absolute():
        path = (base_dir / path).resolve()
    if not path.is_file() or not os.access(path, os.R_OK):
        raise ConfigError(f"{ctx}.{key}: file not found or unreadable: {path}")
    return path


def _parse_vm(raw: dict[str, Any]) -> VmConfig:
    if "vm" not in raw:
        return VmConfig()
    vm = _require_section(raw, "vm", "config")
    ram_mb = vm.get("ram_mb", 4096)
    cpus = vm.get("cpus", 4)
    gl = vm.get("gl", False)
    if isinstance(ram_mb, bool) or not isinstance(ram_mb, int) or ram_mb <= 0:
        raise ConfigError("vm.ram_mb: must be a positive integer")
    if isinstance(cpus, bool) or not isinstance(cpus, int) or cpus <= 0:
        raise ConfigError("vm.cpus: must be a positive integer")
    if not isinstance(gl, bool):
        raise ConfigError("vm.gl: must be a boolean")
    return VmConfig(ram_mb=ram_mb, cpus=cpus, gl=gl)


def load_config(path: Path) -> BoothConfig:
    """Load and validate a distros.toml file"""
    if not path.is_file():
        raise ConfigError(f"Config file not found: {path}")
    try:
        with path.open("rb") as fh:
            raw = tomllib.load(fh)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"Invalid TOML in {path}: {exc}") from exc

    base_dir = path.resolve().parent

    display_section = _require_section(raw, "display", "config")
    display = DisplayConfig(
        teaser_image=_require_file(display_section, "teaser_image", "display", base_dir)
    )

    guest_section = _require_section(raw, "guest", "config")
    guest = GuestConfig(
        locale=_require_str(guest_section, "locale", "guest"),
        keymap=_require_str(guest_section, "keymap", "guest"),
    )

    vm = _parse_vm(raw)

    raw_distros = raw.get("distro")
    if not isinstance(raw_distros, list) or not raw_distros:
        raise ConfigError("config: at least one [[distro]] entry is required")

    seen_distro_ids: set[str] = set()
    seen_flavor_ids: set[str] = set()
    distros: list[DistroConfig] = []

    for d_idx, d_raw in enumerate(raw_distros):
        d_ctx = f"distro[{d_idx}]"
        if not isinstance(d_raw, dict):
            raise ConfigError(f"{d_ctx}: must be a table")
        d_id = _require_id(d_raw, "id", d_ctx)
        if d_id in seen_distro_ids:
            raise ConfigError(f"{d_ctx}.id: duplicate distro id {d_id!r}")
        seen_distro_ids.add(d_id)

        d_name = _require_str(d_raw, "name", d_ctx)
        d_subtitle = _require_str(d_raw, "subtitle", d_ctx)
        d_icon = _require_file(d_raw, "icon", d_ctx, base_dir)

        raw_flavors = d_raw.get("flavor")
        if not isinstance(raw_flavors, list) or not raw_flavors:
            raise ConfigError(
                f"{d_ctx}: at least one [[distro.flavor]] entry is required"
            )

        flavors: list[FlavorConfig] = []
        for f_idx, f_raw in enumerate(raw_flavors):
            f_ctx = f"{d_ctx}.flavor[{f_idx}]"
            if not isinstance(f_raw, dict):
                raise ConfigError(f"{f_ctx}: must be a table")
            f_id = _require_id(f_raw, "id", f_ctx)
            if f_id in seen_flavor_ids:
                raise ConfigError(f"{f_ctx}.id: duplicate flavor id {f_id!r}")
            seen_flavor_ids.add(f_id)

            f_name = _require_str(f_raw, "name", f_ctx)
            f_image = _require_file(f_raw, "image", f_ctx, base_dir)
            f_screenshot = _require_file(f_raw, "screenshot", f_ctx, base_dir)

            raw_bullets = f_raw.get("bullets")
            if (
                not isinstance(raw_bullets, list)
                or not (1 <= len(raw_bullets) <= 3)
                or any(not isinstance(b, str) or not b.strip() for b in raw_bullets)
            ):
                raise ConfigError(
                    f"{f_ctx}.bullets: must be a list of 1 to 3 non-empty strings"
                )
            flavors.append(
                FlavorConfig(
                    id=f_id,
                    name=f_name,
                    image=f_image,
                    screenshot=f_screenshot,
                    bullets=tuple(b.strip() for b in raw_bullets),
                    distro_id=d_id,
                    distro_name=d_name,
                )
            )

        distros.append(
            DistroConfig(
                id=d_id,
                name=d_name,
                subtitle=d_subtitle,
                icon=d_icon,
                flavors=tuple(flavors),
            )
        )

    return BoothConfig(
        display=display,
        guest=guest,
        vm=vm,
        distros=tuple(distros),
    )
