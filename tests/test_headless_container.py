"""Tier 3 whole-container headless Sway integration test.

Runs localhost/opensuse-booth:latest with WLR_BACKENDS=headless, WLR_HEADLESS_OUTPUTS=2,
pre-filled hardware.json (HEADLESS-1 / HEADLESS-2), real Sway, real Firefox Kiosk,
real HTTP backend, and tests/fixtures/fake_qemu_gtk.py.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

import pytest

CONTAINER_IMAGE = os.environ.get("BOOTH_IMAGE", "localhost/opensuse-booth:latest")
REPO_ROOT = Path(__file__).resolve().parent.parent
FAKE_QEMU = Path(__file__).resolve().parent / "fixtures" / "fake_qemu_gtk.py"
SWAYSOCK = "/tmp/booth-runtime/sway-ipc.sock"


def _podman_image_available() -> bool:
    if shutil.which("podman") is None:
        return False
    res = subprocess.run(
        ["podman", "image", "exists", CONTAINER_IMAGE],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return res.returncode == 0


def _exec_json(container: str, cmd: list[str]) -> Any:
    raw = subprocess.check_output(
        ["podman", "exec", "-e", f"SWAYSOCK={SWAYSOCK}", container, *cmd]
    )
    return json.loads(raw)


def _exec_http(container: str, path: str, method: str = "GET") -> tuple[int, Any]:
    script = (
        "import json, sys, urllib.error, urllib.request\n"
        f"url = 'http://127.0.0.2:8080{path}'\n"
        f"req = urllib.request.Request(url, method='{method}', "
        f"data=b'' if '{method}' == 'POST' else None)\n"
        "try:\n"
        "    with urllib.request.urlopen(req, timeout=5) as r:\n"
        "        print(json.dumps([r.status, json.loads(r.read())]))\n"
        "except urllib.error.HTTPError as e:\n"
        "    print(json.dumps([e.code, json.loads(e.read())]))\n"
    )
    raw = subprocess.check_output(
        ["podman", "exec", container, "python3.13", "-c", script]
    )
    status, payload = json.loads(raw)
    return int(status), payload


def _find_windows(
    node: dict[str, Any], output: str | None = None
) -> list[dict[str, Any]]:
    if node.get("type") == "output":
        output = node.get("name")
    found: list[dict[str, Any]] = []
    if node.get("app_id"):
        found.append(
            {
                "app_id": node["app_id"],
                "output": output,
                "fullscreen_mode": node.get("fullscreen_mode"),
                "focused": node.get("focused"),
            }
        )
    for key in ("nodes", "floating_nodes"):
        for child in node.get(key, ()):
            found.extend(_find_windows(child, output))
    return found


@pytest.mark.skipif(
    not _podman_image_available(),
    reason=f"podman or container image {CONTAINER_IMAGE!r} not available",
)
def test_headless_container_kiosk_vm_and_teaser_lifecycle(tmp_path: Path) -> None:
    etc_dir = tmp_path / "etc"
    state_dir = tmp_path / "state"
    images_dir = tmp_path / "images"
    etc_dir.mkdir()
    state_dir.mkdir()
    images_dir.mkdir()

    shutil.copy(REPO_ROOT / "assets" / "teaser.png", etc_dir / "teaser.png")
    shutil.copy(REPO_ROOT / "config" / "icons" / "tumbleweed.svg", etc_dir / "tw.svg")
    shutil.copy(
        REPO_ROOT / "config" / "screenshots" / "tumbleweed-gnome.png",
        etc_dir / "tw.png",
    )
    (images_dir / "dummy.qcow2").write_bytes(b"unused-by-fake-qemu")

    (etc_dir / "distros.toml").write_text(
        """
[display]
teaser_image = "/etc/booth/teaser.png"

[guest]
locale = "en_US.UTF-8"
keymap = "us"

[[distro]]
id = "tumbleweed"
name = "Tumbleweed"
subtitle = "Rolling release."
icon = "/etc/booth/tw.svg"

  [[distro.flavor]]
  id = "tumbleweed-gnome"
  name = "GNOME"
  image = "/var/lib/booth/images/dummy.qcow2"
  screenshot = "/etc/booth/tw.png"
  bullets = ["Always up to date"]
""",
        encoding="utf-8",
    )
    (state_dir / "hardware.json").write_text(
        json.dumps(
            {
                "touch_output": {"name": "HEADLESS-1"},
                "tv_output": {"name": "HEADLESS-2"},
            }
        ),
        encoding="utf-8",
    )

    container = f"booth-headless-test-{os.getpid()}"
    proc = subprocess.Popen(
        [
            "podman",
            "run",
            "--rm",
            "--init",
            "--name",
            container,
            "--userns=keep-id:uid=1000,gid=1000",
            "--user=1000:1000",
            "--cap-drop=all",
            "--cap-add=SYS_CHROOT",
            "--shm-size=512m",
            "--security-opt",
            "label=disable",
            "--volume",
            f"{etc_dir}:/etc/booth:ro",
            "--volume",
            f"{state_dir}:/var/lib/booth/state:rw",
            "--volume",
            f"{images_dir}:/var/lib/booth/images:ro",
            "--volume",
            f"{FAKE_QEMU}:/usr/local/bin/fake-qemu-gtk:ro",
            CONTAINER_IMAGE,
            "--mode",
            "headless",
            "--vm-cmd",
            "python3.13 /usr/local/bin/fake-qemu-gtk",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )

    try:
        # Wait for Firefox to map on HEADLESS-1 and seat0 to sit on workspace teaser.
        deadline = time.monotonic() + 45.0
        while time.monotonic() < deadline:
            assert proc.poll() is None, f"Container exited early: {proc.stderr.read()}"  # type: ignore[union-attr]
            try:
                tree = _exec_json(container, ["swaymsg", "-t", "get_tree", "-r"])
                outputs = _exec_json(container, ["swaymsg", "-t", "get_outputs", "-r"])
            except subprocess.CalledProcessError:
                time.sleep(0.5)
                continue
            wins = _find_windows(tree)
            tv = next((o for o in outputs if o["name"] == "HEADLESS-2"), None)
            if (
                any(
                    w["app_id"].startswith("firefox") and w["output"] == "HEADLESS-1"
                    for w in wins
                )
                and tv
                and tv.get("current_workspace") == "teaser"
            ):
                break
            time.sleep(0.5)
        else:
            pytest.fail("Timed out waiting for headless booth startup")

        # Launch VM via HTTP API -> qemu-fixture maps fullscreen on HEADLESS-2.
        status, payload = _exec_http(
            container, "/api/launch/tumbleweed-gnome", method="POST"
        )
        assert status == 200 and payload["active_id"] == "tumbleweed-gnome"

        deadline = time.monotonic() + 15.0
        while time.monotonic() < deadline:
            tree = _exec_json(container, ["swaymsg", "-t", "get_tree", "-r"])
            wins = _find_windows(tree)
            if any(w["app_id"].startswith("qemu") for w in wins):
                break
            time.sleep(0.25)
        else:
            pytest.fail("Fixture VM window did not map on Sway")

        ff_win = next(w for w in wins if w["app_id"].startswith("firefox"))
        vm_win = next(w for w in wins if w["app_id"].startswith("qemu"))
        assert ff_win["output"] == "HEADLESS-1" and ff_win["fullscreen_mode"] == 1
        assert vm_win["output"] == "HEADLESS-2" and vm_win["fullscreen_mode"] == 1

        # Closing the QEMU window simulates guest exit and returns to teaser.
        subprocess.run(
            [
                "podman",
                "exec",
                "-e",
                f"SWAYSOCK={SWAYSOCK}",
                container,
                "swaymsg",
                '[app_id="^qemu"] kill',
            ],
            check=True,
        )

        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline:
            status, payload = _exec_http(container, "/api/status")
            outputs = _exec_json(container, ["swaymsg", "-t", "get_outputs", "-r"])
            tv = next(o for o in outputs if o["name"] == "HEADLESS-2")
            if payload["active_id"] is None and tv.get("current_workspace") == "teaser":
                break
            time.sleep(0.25)
        else:
            pytest.fail("VM exit did not clear status and return HEADLESS-2 to teaser")
    finally:
        subprocess.run(
            ["podman", "rm", "-f", container],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        proc.wait(timeout=10)


@pytest.mark.skipif(
    not _podman_image_available(),
    reason=f"podman or container image {CONTAINER_IMAGE!r} not available",
)
def test_headless_container_uses_bundled_config_and_fails_on_missing_qcow2(
    tmp_path: Path,
) -> None:
    etc_dir = tmp_path / "etc"
    state_dir = tmp_path / "state"
    images_dir = tmp_path / "images"
    etc_dir.mkdir()
    state_dir.mkdir()
    images_dir.mkdir()

    # Empty /etc/booth -> falls back to bundled /usr/share/booth/config/distros.toml
    # and must fail fast because its configured .qcow2 files are absent.
    res = subprocess.run(
        [
            "podman",
            "run",
            "--rm",
            "--userns=keep-id:uid=1000,gid=1000",
            "--user=1000:1000",
            "--cap-drop=all",
            "--security-opt",
            "label=disable",
            "--volume",
            f"{etc_dir}:/etc/booth:ro",
            "--volume",
            f"{state_dir}:/var/lib/booth/state:rw",
            "--volume",
            f"{images_dir}:/var/lib/booth/images:ro",
            CONTAINER_IMAGE,
            "--mode",
            "headless",
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert res.returncode != 0
    assert "file not found" in res.stderr
