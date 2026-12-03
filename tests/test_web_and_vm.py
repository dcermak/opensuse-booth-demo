"""Tier 2 tests: real ThreadingHTTPServer, rendered HTML, and VM subprocesses."""

from __future__ import annotations

import json
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from booth.config import BoothConfig, load_config
from booth.firmware import OvmfFirmware
from booth.vm import VmManager, build_qemu_command
from booth.web import BoothHTTPServer


def _request(url: str, method: str = "GET") -> tuple[int, bytes, str]:
    req = urllib.request.Request(
        url, method=method, data=b"" if method == "POST" else None
    )
    try:
        with urllib.request.urlopen(req) as resp:
            return resp.status, resp.read(), resp.headers.get("Content-Type", "")
    except urllib.error.HTTPError as err:
        return err.code, err.read(), err.headers.get("Content-Type", "")


def test_build_qemu_command_options(
    write_distros_toml: Callable[[str], Path],
) -> None:
    cfg = load_config(
        write_distros_toml("\n[vm]\nram_mb = 6144\ncpus = 6\ngl = true\n")
    )
    fw = OvmfFirmware(
        code_path=Path("/usr/share/qemu/ovmf-code.bin"),
        code_format="raw",
        vars_path=Path("/usr/share/qemu/ovmf-vars.bin"),
        vars_format="raw",
    )
    flavor = cfg.flavors_by_id["tumbleweed-gnome"]

    cmd = build_qemu_command(flavor, cfg, fw, kvm=True)
    assert cmd[3:7] == ["-accel", "kvm", "-cpu", "host"]
    assert "-m" in cmd and cmd[cmd.index("-m") + 1] == "6144"
    assert "-smp" in cmd and cmd[cmd.index("-smp") + 1] == "6"
    assert "virtio-vga-gl" in cmd
    assert "gtk,full-screen=on,show-menubar=off,show-tabs=off,gl=on" in cmd
    assert "virtio-net-pci,netdev=net0,romfile=" in cmd
    assert f"file={flavor.image},format=qcow2,if=virtio,snapshot=on" in cmd
    assert "type=11,value=io.systemd.credential:booth.locale=de_DE.UTF-8" in cmd
    assert "type=11,value=io.systemd.credential:booth.keymap=de" in cmd

    cfg_no_gl = replace(cfg, vm=replace(cfg.vm, gl=False))
    cmd_no_gl = build_qemu_command(flavor, cfg_no_gl, fw, kvm=True)
    assert "virtio-vga" in cmd_no_gl
    assert "gtk,full-screen=on,show-menubar=off,show-tabs=off" in cmd_no_gl
    assert "virtio-net-pci,netdev=net0,romfile=" in cmd_no_gl

    cmd_tcg = build_qemu_command(flavor, cfg, fw, kvm=False)
    assert cmd_tcg[3:7] == ["-accel", "tcg", "-cpu", "max"]


def test_http_server_static_api_and_subprocess_lifecycle(
    booth_config: BoothConfig,
) -> None:
    events: list[str] = []
    exited = threading.Event()
    spawn_gate = threading.Event()
    spawn_started = threading.Event()
    spawn_gate.set()

    def spawn_fn(flavor):
        spawn_started.set()
        spawn_gate.wait(timeout=5)
        duration = "0.2" if flavor.id == "kalpa" else "30"
        return subprocess.Popen(
            [sys.executable, "-c", f"import time; time.sleep({duration})"]
        )

    def on_exit() -> None:
        events.append("teaser")
        exited.set()

    mgr = VmManager(
        booth_config,
        spawn_fn=spawn_fn,
        on_vm_start=lambda: events.append("vm"),
        on_vm_exit=on_exit,
    )
    server = BoothHTTPServer(booth_config, mgr, host="127.0.0.1", port=0)
    port = server.server_address[1]
    base = f"http://127.0.0.1:{port}"
    thread = threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True
    )
    thread.start()

    try:
        # 1. Index HTML and static assets are served locally with zero external URLs.
        status, body, ctype = _request(f"{base}/")
        assert status == 200
        assert "text/html" in ctype
        html = body.decode("utf-8")
        assert "Tumbleweed" in html and "Kalpa" in html
        assert "http://" not in html and "https://" not in html

        for asset_url in (
            "/static/booth.css",
            "/static/booth.js",
            "/static/icons/opensuse-logo.svg",
            "/static/distros/tumbleweed.svg",
            "/static/screenshots/tumbleweed-gnome.png",
        ):
            st, data, _ = _request(f"{base}{asset_url}")
            assert st == 200 and len(data) > 0

        # Path traversal is rejected.
        st, _, _ = _request(f"{base}/static/../../pyproject.toml")
        assert st == 404

        # 2. Initial status & error codes.
        st, body, _ = _request(f"{base}/api/status")
        assert st == 200 and json.loads(body) == {
            "active_id": None,
            "active_name": None,
        }

        st, _, _ = _request(f"{base}/api/reset", method="POST")
        assert st == 409

        st, _, _ = _request(f"{base}/api/launch/nonexistent", method="POST")
        assert st == 404

        # 3. Launch and switch (generation guard must suppress the old exit).
        st, body, _ = _request(f"{base}/api/launch/tumbleweed-gnome", method="POST")
        assert st == 200 and json.loads(body) == {
            "active_id": "tumbleweed-gnome",
            "active_name": "Tumbleweed GNOME",
        }
        assert events == ["vm"]

        # Concurrent launch while blocked in spawn_fn returns 409 Conflict.
        spawn_gate.clear()
        spawn_started.clear()
        first_result: list[int] = []

        def do_switch() -> None:
            code, _, _ = _request(f"{base}/api/launch/tumbleweed-kde", method="POST")
            first_result.append(code)

        t = threading.Thread(target=do_switch)
        t.start()
        assert spawn_started.wait(timeout=5)
        st_busy, _, _ = _request(f"{base}/api/reset", method="POST")
        assert st_busy == 409
        spawn_gate.set()
        t.join(timeout=5)
        assert first_result == [200]
        assert "teaser" not in events

        # Reset restarts current flavor.
        st, body, _ = _request(f"{base}/api/reset", method="POST")
        assert st == 200 and json.loads(body)["active_id"] == "tumbleweed-kde"

        # 4. Short-lived kalpa process exits naturally and returns to teaser.
        exited.clear()
        st, body, _ = _request(f"{base}/api/launch/kalpa", method="POST")
        assert st == 200 and json.loads(body) == {
            "active_id": "kalpa",
            "active_name": "Kalpa",
        }
        assert exited.wait(timeout=5)
        st, body, _ = _request(f"{base}/api/status")
        assert st == 200 and json.loads(body) == {
            "active_id": None,
            "active_name": None,
        }
        assert events[-1] == "teaser"
    finally:
        mgr.shutdown()
        server.shutdown()
        server.server_close()
