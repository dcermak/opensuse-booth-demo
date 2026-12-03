"""Container entrypoint supervising HTTP backend, Sway, Firefox Kiosk, and QEMU VMs."""

from __future__ import annotations

import os
import shlex
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from booth.config import BoothConfig, FlavorConfig, load_config
from booth.discovery import (
    DEFAULT_IMAGES_DIR,
    DEFAULT_STATE_PATH,
    discover_and_configure,
)
from booth.firmware import find_ovmf_firmware
from booth.sway import (
    SwayClient,
    SwayTreeNode,
    is_socket,
    prepare_sway_env,
    sway_quote,
)
from booth.vm import VmManager, build_qemu_command, stop_process
from booth.web import DEFAULT_HOST, DEFAULT_PORT, BoothHTTPServer

EXIT_OUTPUT_CHANGED = 75

_SWAY_CONF = """default_border none
default_floating_border none
focus_follows_mouse no
mouse_warping none
output * dpms on
"""

_FIREFOX_USER_JS = """user_pref("apz.allow_zooming", false);
user_pref("network.captive-portal-service.enabled", false);
user_pref("browser.quitShortcut.disabled", true);
user_pref("browser.tabs.closeWindowWithLastTab", false);
user_pref("browser.shell.checkDefaultBrowser", false);
user_pref("browser.aboutwelcome.enabled", false);
user_pref("browser.startup.homepage_override.mstone", "ignore");
"""


def _wait_tcp(host: str, port: int, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((host, port), timeout=0.2):
                return
        except OSError:
            time.sleep(0.05)
    raise RuntimeError(f"HTTP server did not start on {host}:{port}")


def _wait_sway_sockets(
    sway_proc: subprocess.Popen[Any],
    runtime_dir: Path,
    swaysock: Path,
    timeout: float = 15.0,
) -> str:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if sway_proc.poll() is not None:
            raise RuntimeError(f"sway exited early with code {sway_proc.returncode}")
        if is_socket(swaysock):
            for candidate in sorted(runtime_dir.glob("wayland-*")):
                if is_socket(candidate):
                    return candidate.name
        time.sleep(0.1)
    raise RuntimeError(f"Sway sockets did not appear in {runtime_dir}")


def _tree_has_app_id(node: SwayTreeNode, prefix: str) -> bool:
    app_id = node.get("app_id")
    if isinstance(app_id, str) and app_id.startswith(prefix):
        return True
    for child in (*node.get("nodes", ()), *node.get("floating_nodes", ())):
        if _tree_has_app_id(child, prefix):
            return True
    return False


def _wait_firefox_mapped(
    sway: SwayClient,
    ff_proc: subprocess.Popen[Any],
    sway_proc: subprocess.Popen[Any],
    timeout: float = 30.0,
) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if ff_proc.poll() is not None:
            raise RuntimeError(f"Firefox exited early with code {ff_proc.returncode}")
        if sway_proc.poll() is not None:
            raise RuntimeError(f"Sway exited early with code {sway_proc.returncode}")
        if _tree_has_app_id(sway.get_tree(), "firefox"):
            return
        time.sleep(0.2)
    raise RuntimeError("Firefox window did not map on Sway")


def _exit_when_outputs_change(
    sway: SwayClient,
    stop_event: threading.Event,
    set_exit_code: Callable[[int], None],
) -> None:
    """Abort the session if the connected display set changes.

    When the TV powers off or switches HDMI input, Sway automatically migrates
    ``workspace vm`` onto the remaining touchscreen output, covering Firefox
    Kiosk. Subscribing to Sway ``output`` events and exiting with
    ``EXIT_OUTPUT_CHANGED`` (75) lets systemd restart the container cleanly so
    discovery waits for both outputs again.

    """

    def _output_names() -> list[str]:
        return sorted(o["name"] for o in sway.get_outputs())

    try:
        initial = _output_names()
        with sway.subscribe(["output"]) as events:
            for event in events:
                if stop_event.is_set():
                    return
                if "change" in event and _output_names() != initial:
                    print(
                        "Connected output set changed; exiting for restart",
                        file=sys.stderr,
                    )
                    set_exit_code(EXIT_OUTPUT_CHANGED)
                    stop_event.set()
                    return
    except Exception as exc:
        if not stop_event.is_set():
            print(f"Output watcher ended unexpectedly: {exc}", file=sys.stderr)
            set_exit_code(1)
            stop_event.set()


def run_supervisor(
    *,
    config_path: Path,
    state_path: Path = DEFAULT_STATE_PATH,
    images_dir: Path = DEFAULT_IMAGES_DIR,
    mode: str = "hardware",
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    vm_cmd_override: str | None = None,
) -> int:
    """Supervise the booth kiosk session from startup through teardown.

    Startup follows a strict order to avoid race conditions and stray focus:

    1. Validate ``distros.toml`` and locate split OVMF firmware up front so
       misconfiguration fails fast before starting Sway or Firefox
    2. Start the loopback HTTP server first so Firefox Kiosk never hits a
       connection error on initial load
    3. Launch Sway with a minimal config, wait for ``SWAYSOCK`` and its
       ``wayland-*`` socket, and export ``WAYLAND_DISPLAY`` only to child
       clients (Firefox and QEMU).
    4. Run hardware discovery and two-seat isolation (``seat0`` on the TV,
       ``seat touch`` on the touchscreen), pin workspaces and fullscreen
       window rules, and start ``_exit_when_outputs_change`` to guard against
       output disconnects.
    5. Launch ephemeral Firefox Kiosk on ``workspace kiosk``, wait until the
       window maps, then immediately switch ``seat0`` to ``workspace teaser``
       so the audience keyboard can never type into Firefox.

    Supervises Sway and Firefox until ``SIGTERM``/``SIGINT`` (returns ``0``), an
    output hotplug change (returns ``EXIT_OUTPUT_CHANGED``), or an unexpected
    child/server exit (returns ``1``), tearing down the VM, HTTP server,
    Firefox, and Sway in ``finally``.
    """
    config: BoothConfig = load_config(config_path)
    firmware = None if vm_cmd_override else find_ovmf_firmware()

    runtime_dir = Path(os.environ.get("XDG_RUNTIME_DIR", "/tmp/booth-runtime"))
    runtime_dir.mkdir(parents=True, exist_ok=True)
    runtime_dir.chmod(0o700)

    swaysock = runtime_dir / "sway-ipc.sock"
    if swaysock.exists():
        swaysock.unlink()

    sway_env = prepare_sway_env(mode, runtime_dir, swaysock)
    client_env = sway_env.copy()
    client_env["MOZ_ENABLE_WAYLAND"] = "1"
    client_env["GDK_BACKEND"] = "wayland"
    client_env.setdefault("GLYCIN_DISABLE_SANDBOX", "i-know-the-risks")
    sway = SwayClient(env=client_env)

    stop_event = threading.Event()
    exit_code_lock = threading.Lock()
    exit_code: int | None = None

    def set_exit_code(code: int) -> None:
        nonlocal exit_code
        with exit_code_lock:
            if exit_code is None:
                exit_code = code

    def _handle_signal(_signum: int, _frame: Any) -> None:
        set_exit_code(0)
        stop_event.set()

    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    def spawn_vm(flavor: FlavorConfig) -> subprocess.Popen[Any]:
        if vm_cmd_override:
            cmd = shlex.split(vm_cmd_override)
            vm_env = client_env.copy()
            vm_env["BOOTH_FLAVOR_ID"] = flavor.id
            vm_env["BOOTH_FLAVOR_IMAGE"] = str(flavor.image)
            return subprocess.Popen(cmd, env=vm_env)
        assert firmware is not None
        cmd = build_qemu_command(flavor, config, firmware)
        return subprocess.Popen(cmd, env=client_env)

    vm_manager = VmManager(
        config,
        spawn_fn=spawn_vm,
        on_vm_start=lambda: sway.command("workspace vm"),
        on_vm_exit=lambda: sway.command("workspace teaser"),
    )

    # 1. Start the loopback HTTP server first so Firefox never loads an error page.
    server = BoothHTTPServer(config, vm_manager, host=host, port=port)

    def _serve_http() -> None:
        try:
            server.serve_forever(poll_interval=0.25)
        except Exception as exc:
            if not stop_event.is_set():
                print(f"HTTP server crashed: {exc}", file=sys.stderr)
                set_exit_code(1)
                stop_event.set()

    http_thread = threading.Thread(target=_serve_http, daemon=True)
    http_thread.start()

    sway_proc: subprocess.Popen[Any] | None = None
    ff_proc: subprocess.Popen[Any] | None = None

    with tempfile.TemporaryDirectory(
        prefix="booth-firefox-", dir=str(runtime_dir)
    ) as ff_profile_str:
        ff_profile = Path(ff_profile_str)
        try:
            _wait_tcp(host, port)

            # 2. Start Sway and export its Wayland socket for Firefox and QEMU.
            sway_conf = runtime_dir / "sway.conf"
            sway_conf.write_text(_SWAY_CONF, encoding="utf-8")
            sway_proc = subprocess.Popen(["sway", "-c", str(sway_conf)], env=sway_env)
            wayland_display = _wait_sway_sockets(sway_proc, runtime_dir, swaysock)
            client_env["WAYLAND_DISPLAY"] = wayland_display

            # 3. Discover displays/inputs, configure seats, pin workspaces & rules.
            displays = discover_and_configure(
                sway,
                hardware=(mode == "hardware"),
                state_path=state_path,
                images_dir=images_dir,
            )
            print(
                f"Configured outputs: touch={displays.touch_output} "
                f"tv={displays.tv_output}",
                file=sys.stderr,
            )

            sway.command(f"workspace kiosk output {sway_quote(displays.touch_output)}")
            sway.command(f"workspace vm output {sway_quote(displays.tv_output)}")
            sway.command(f"workspace teaser output {sway_quote(displays.tv_output)}")
            sway.command(
                f"output {sway_quote(displays.tv_output)} bg "
                f"{sway_quote(str(config.display.teaser_image))} fill"
            )
            sway.command('assign [app_id="^firefox"] workspace kiosk')
            sway.command('for_window [app_id="^firefox"] fullscreen enable')
            sway.command('assign [app_id="^qemu"] workspace vm')
            sway.command('for_window [app_id="^qemu"] fullscreen enable')

            threading.Thread(
                target=_exit_when_outputs_change,
                args=(sway, stop_event, set_exit_code),
                daemon=True,
            ).start()

            # 4. Launch ephemeral Firefox Kiosk on touchscreen, then focus TV.
            (ff_profile / "user.js").write_text(_FIREFOX_USER_JS, encoding="utf-8")
            sway.command("workspace kiosk")
            ff_proc = subprocess.Popen(
                [
                    "firefox",
                    "--no-remote",
                    "--profile",
                    str(ff_profile),
                    "--kiosk",
                    f"http://{host}:{port}/",
                ],
                env=client_env,
            )
            _wait_firefox_mapped(sway, ff_proc, sway_proc)
            sway.command("workspace teaser")

            # 5. Supervise long-lived children; exit on any child exit or output change.
            while not stop_event.is_set():
                if sway_proc.poll() is not None:
                    print(
                        f"Sway exited with code {sway_proc.returncode}", file=sys.stderr
                    )
                    set_exit_code(1)
                    break
                if ff_proc.poll() is not None:
                    print(
                        f"Firefox exited with code {ff_proc.returncode}",
                        file=sys.stderr,
                    )
                    set_exit_code(1)
                    break
                stop_event.wait(0.25)

            return exit_code if exit_code is not None else 1
        finally:
            stop_event.set()
            vm_manager.shutdown()
            server.shutdown()
            server.server_close()
            stop_process(ff_proc)
            stop_process(sway_proc)
