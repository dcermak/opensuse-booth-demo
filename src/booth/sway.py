"""Thin subprocess wrapper around swaymsg for Sway IPC commands and events."""

from __future__ import annotations

import json
import os
import stat
import subprocess
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import NotRequired, TypedDict, cast


class SwayMode(TypedDict):
    width: int
    height: int
    refresh: NotRequired[int]
    picture_aspect_ratio: NotRequired[str]


class SwayOutput(TypedDict):
    name: str
    make: NotRequired[str]
    model: NotRequired[str]
    serial: NotRequired[str]
    modes: NotRequired[list[SwayMode]]
    current_mode: NotRequired[SwayMode | None]
    current_workspace: NotRequired[str | None]
    active: NotRequired[bool]


class SwayInput(TypedDict):
    identifier: str
    type: str
    name: NotRequired[str]
    vendor: NotRequired[int]
    product: NotRequired[int]


class SwayTreeNode(TypedDict):
    app_id: NotRequired[str | None]
    nodes: NotRequired[list[SwayTreeNode]]
    floating_nodes: NotRequired[list[SwayTreeNode]]
    type: NotRequired[str]
    name: NotRequired[str | None]


class SwayBindingInfo(TypedDict, total=False):
    command: str
    symbol: str | None
    input_type: str


class SwayEvent(TypedDict, total=False):
    change: str
    binding: SwayBindingInfo
    input: SwayInput


def sway_quote(value: str) -> str:
    """Double-quote a token for Sway IPC commands."""
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def is_socket(path: Path) -> bool:
    """Return True if ``path`` exists and is a Unix socket."""
    try:
        return stat.S_ISSOCK(path.stat().st_mode)
    except OSError:
        return False


def prepare_sway_env(mode: str, runtime_dir: Path, swaysock: Path) -> dict[str, str]:
    """Build the wlroots/Sway environment for hardware, nested, or headless mode."""
    env = os.environ.copy()
    env["XDG_RUNTIME_DIR"] = str(runtime_dir)
    env["SWAYSOCK"] = str(swaysock)
    env.pop("DISPLAY", None)

    if mode == "hardware":
        seatd_sock = Path(env.get("SEATD_SOCK", "/run/seatd.sock"))
        if not is_socket(seatd_sock):
            raise RuntimeError(f"Missing seatd socket: {seatd_sock}")
        env["WLR_BACKENDS"] = "drm,libinput"
        env["LIBSEAT_BACKEND"] = "seatd"
        env["SEATD_SOCK"] = str(seatd_sock)
        env.pop("WAYLAND_DISPLAY", None)
    elif mode == "nested":
        if not env.get("WAYLAND_DISPLAY"):
            raise RuntimeError("WAYLAND_DISPLAY must be set for nested mode")
        env["WLR_BACKENDS"] = "wayland"
        env["WLR_WL_OUTPUTS"] = "2"
        env.pop("LIBSEAT_BACKEND", None)
        env.pop("SEATD_SOCK", None)
    elif mode == "headless":
        env["WLR_BACKENDS"] = "headless"
        env["WLR_HEADLESS_OUTPUTS"] = "2"
        env.pop("WAYLAND_DISPLAY", None)
        env.pop("LIBSEAT_BACKEND", None)
        env.pop("SEATD_SOCK", None)
    else:
        raise ValueError(
            f"Unsupported mode: {mode!r} (expected hardware, nested, or headless)"
        )

    return env


class SwaySubscription:
    """Context-managed stream of Sway IPC event objects."""

    def __init__(self, proc: subprocess.Popen[str]) -> None:
        self._proc = proc

    def __enter__(self) -> SwaySubscription:
        return self

    def __iter__(self) -> Iterator[SwayEvent]:
        if self._proc.stdout is None:
            return
        for line in self._proc.stdout:
            line = line.strip()
            if line:
                yield cast(SwayEvent, json.loads(line))

    def __exit__(self, *_exc: object) -> None:
        self._proc.kill()
        self._proc.wait()


class SwayClient:
    """Execute Sway commands, IPC queries, and event subscriptions."""

    def __init__(self, env: Mapping[str, str] | None = None) -> None:
        self._env = dict(env) if env is not None else None

    def command(self, cmd: str) -> None:
        subprocess.run(
            ["swaymsg", "--", cmd],
            check=True,
            stdout=subprocess.DEVNULL,
            env=self._env,
        )

    def _query(self, kind: str) -> object:
        raw = subprocess.check_output(
            ["swaymsg", "-t", kind, "-r"],
            env=self._env,
        )
        return json.loads(raw)

    def get_outputs(self) -> list[SwayOutput]:
        return cast(list[SwayOutput], self._query("get_outputs"))

    def get_inputs(self) -> list[SwayInput]:
        return cast(list[SwayInput], self._query("get_inputs"))

    def get_tree(self) -> SwayTreeNode:
        return cast(SwayTreeNode, self._query("get_tree"))

    def subscribe(self, events: list[str]) -> SwaySubscription:
        proc = subprocess.Popen(
            ["swaymsg", "-t", "subscribe", "-m", "-r", json.dumps(events)],
            stdout=subprocess.PIPE,
            text=True,
            env=self._env,
        )
        return SwaySubscription(proc)
