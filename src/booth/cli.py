"""CLI entrypoint for the openSUSE booth demo container."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from booth.config import ConfigError
from booth.discovery import DEFAULT_IMAGES_DIR, DEFAULT_STATE_PATH, DiscoveryError
from booth.supervisor import run_supervisor
from booth.web import DEFAULT_HOST, DEFAULT_PORT

OVERRIDE_CONFIG_PATH = Path("/etc/booth/distros.toml")
BUILTIN_CONFIG_PATH = Path("/usr/share/booth/config/distros.toml")


def resolve_default_config(
    override_path: Path = OVERRIDE_CONFIG_PATH,
    builtin_path: Path = BUILTIN_CONFIG_PATH,
) -> Path:
    if override_path.exists():
        return override_path
    return builtin_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="booth-demo",
        description="Run the openSUSE booth interactive VM kiosk.",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="Path to distros.toml (default: /etc/booth/distros.toml or built-in)",
    )
    parser.add_argument(
        "--state",
        type=Path,
        default=DEFAULT_STATE_PATH,
        help=f"Path to hardware.json (default: {DEFAULT_STATE_PATH})",
    )
    parser.add_argument(
        "--images-dir",
        type=Path,
        default=DEFAULT_IMAGES_DIR,
        help=f"Directory with status PNGs (default: {DEFAULT_IMAGES_DIR})",
    )
    parser.add_argument(
        "--mode",
        choices=("hardware", "nested", "headless"),
        default="hardware",
        help="Wayland backend mode (default: hardware)",
    )
    parser.add_argument(
        "--host",
        default=DEFAULT_HOST,
        help=f"HTTP bind address (default: {DEFAULT_HOST})",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=DEFAULT_PORT,
        help=f"HTTP bind port (default: {DEFAULT_PORT})",
    )
    parser.add_argument(
        "--vm-cmd",
        default=None,
        help=argparse.SUPPRESS,
    )
    args = parser.parse_args(argv)

    config_path = args.config if args.config is not None else resolve_default_config()

    try:
        return run_supervisor(
            config_path=config_path,
            state_path=args.state,
            images_dir=args.images_dir,
            mode=args.mode,
            host=args.host,
            port=args.port,
            vm_cmd_override=args.vm_cmd,
        )
    except (ConfigError, DiscoveryError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
