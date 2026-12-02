#!/usr/bin/env python3
"""Two-step headless QEMU build and booth-mode smoke test for KIWI guest images.

Raw KIWI images still have first-boot work left (SELinux relabeling, Kalpa's
Flathub app installation, initial desktop caches), which would otherwise run for
each new visitor on VM boot.

This script finalizes a raw KIWI `.qcow2` in two QEMU passes:

1. Pass 1 (write-through finalization on a copy): Boots a sparse working copy of
   the raw KIWI image with networking and reboots enabled so SELinux relabeling
   and Kalpa's `kalpa-firstboot` complete in the base disk. Before shutting
   down, the guest probe removes saved KDE display geometry, resets welcome-app
   "seen" markers so visitors still get the welcome screens, and runs `fstrim`.
   Finalizing into a copy ensures a failed pass never corrupts the raw KIWI
   build output. The finalized copy is then compacted into `output_qcow2`.

2. Pass 2 (booth-mode smoke test): Boots `output_qcow2` under booth runtime
   conditions (`snapshot=on`, ephemeral OVMF NVRAM, offline slirp, and test
   SMBIOS locale/keymap credentials) to verify what visitors actually
   experience: zero unexpected resets, an active `demo` session, zero failed
   systemd units, and working locale/keymap injection.

In both passes, guest-side automation (`booth-finalize.service`) is triggered only
by attaching a temporary virtio-serial port named `booth.finalize`. That serial
port is missing in the actual demo.

"""

import argparse
import fnmatch
import glob
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

TEST_LOCALE = "de_DE.UTF-8"
TEST_KEYMAP = "de"


@dataclass(frozen=True)
class OvmfFirmware:
    """Resolved split UEFI flash pair for QEMU `-drive if=pflash`."""

    code_path: Path
    code_format: str
    vars_path: Path
    vars_format: str


@dataclass(frozen=True)
class GuestProbeReport:
    """Typed status payload emitted by `booth-finalize.sh` over the
    `booth.finalize` port

    """

    mode: str
    ok: bool
    target: str
    session: str | None
    failed_units: tuple[str, ...]
    locale: str | None
    keymap: str | None
    flatpak_apps: int
    uptime_sec: float

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "GuestProbeReport":
        return cls(
            mode=str(data["mode"]),
            ok=bool(data["ok"]),
            target=str(data["target"]),
            session=str(data["session"]) if data.get("session") else None,
            failed_units=tuple(str(u) for u in data.get("failed_units", ())),
            locale=str(data["locale"]) if data.get("locale") else None,
            keymap=str(data["keymap"]) if data.get("keymap") else None,
            flatpak_apps=int(data.get("flatpak_apps", 0)),
            uptime_sec=float(data.get("uptime_sec", 0.0)),
        )


@dataclass(frozen=True)
class QemuPassResult:
    """Outcome of a single headless QEMU pass."""

    report: GuestProbeReport | None
    exit_code: int
    timed_out: bool
    resets: int


def find_ovmf_firmware() -> OvmfFirmware:
    """Discover split non-SMM, non-Secure-Boot x86_64 OVMF firmware.

    OVMF file paths and image formats (`raw` vs `qcow2`) differ across
    openSUSE, Fedora, and Ubuntu CI runners. Reading QEMU's standard firmware
    descriptors under `/usr/share/qemu/firmware/*.json` avoids hardcoding
    distro-specific paths while matching the booth container's discovery logic.
    """
    for path in sorted(glob.glob("/usr/share/qemu/firmware/*.json")):
        with open(path, encoding="utf-8") as fh:
            desc = json.load(fh)
        mapping = desc.get("mapping", {})
        feats = set(desc.get("features", []))
        targets = desc.get("targets", [])

        # Require split pflash (per QEMU's firmware schema, an omitted
        # mapping.mode defaults to "split") so firmware code can be mounted
        # readonly=on (unit=0) and NVRAM vars opened snapshot=on (unit=1).
        # Skip SMM and Secure Boot builds to match the booth's plain q35 config.
        is_split_flash = (
            mapping.get("device") == "flash"
            and mapping.get("mode", "split") == "split"
            and "executable" in mapping
            and "nvram-template" in mapping
        )
        is_plain_uefi = "requires-smm" not in feats and "secure-boot" not in feats
        matches_q35 = any(
            t.get("architecture") == "x86_64"
            and any(fnmatch.fnmatch("pc-q35-9.0", pat) for pat in t.get("machines", []))
            for t in targets
        )
        if not (is_split_flash and is_plain_uefi and matches_q35):
            continue

        # executable -> read-only firmware code (pflash unit=0)
        # nvram-template -> NVRAM vars template opened with snapshot=on (pflash unit=1)
        exe = mapping["executable"]
        nv = mapping["nvram-template"]
        code_path = Path(exe["filename"])
        vars_path = Path(nv["filename"])
        if code_path.exists() and vars_path.exists():
            return OvmfFirmware(
                code_path=code_path,
                code_format=str(exe["format"]),
                vars_path=vars_path,
                vars_format=str(nv["format"]),
            )

    raise RuntimeError(
        "No suitable split non-SMM x86_64 OVMF firmware descriptor found"
    )


class QmpMonitor:
    """Background QMP client for observing guest resets and capturing
    screenshots

    Because QEMU runs headlessly (`-display none`) and guest reboots are allowed
    (for first-boot SELinux relabeling), QEMU's exit code alone cannot tell
    whether a guest looped through unexpected resets (e.g. a broken relabel or
    MicroOS `health-checker` rollback) or show what is on screen when a boot
    hangs.

    This monitor connects to QEMU's QMP Unix socket in a daemon thread,
    completes the `qmp_capabilities` handshake, counts asynchronous `RESET`
    events so Pass 2 can assert zero resets, and exposes `screendump()` to save
    the `virtio-gpu-pci` framebuffer as a `.ppm` image on timeout or smoke-test
    completion.

    """

    def __init__(self, sock_path: Path) -> None:
        self.sock_path = sock_path
        self.resets = 0
        self._lock = threading.Lock()
        self._sock: socket.socket | None = None
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def _run(self) -> None:
        deadline = time.monotonic() + 30.0
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        while not self._stop.is_set() and time.monotonic() < deadline:
            try:
                sock.connect(str(self.sock_path))
                break
            except OSError:
                time.sleep(0.2)
        else:
            sock.close()
            return

        sock.settimeout(0.5)
        with self._lock:
            self._sock = sock
        try:
            sock.sendall(b'{"execute":"qmp_capabilities"}\n')
            buf = b""
            while not self._stop.is_set():
                try:
                    chunk = sock.recv(4096)
                    if not chunk:
                        break
                    buf += chunk
                    while b"\n" in buf:
                        line, buf = buf.split(b"\n", 1)
                        try:
                            msg = json.loads(line.decode("utf-8", errors="replace"))
                        except json.JSONDecodeError:
                            continue
                        if msg.get("event") == "RESET":
                            with self._lock:
                                self.resets += 1
                except socket.timeout:
                    continue
        except OSError:
            pass
        finally:
            with self._lock:
                self._sock = None
            sock.close()

    def screendump(self, out_path: Path) -> bool:
        with self._lock:
            if self._sock is None:
                return False
            cmd = json.dumps(
                {"execute": "screendump", "arguments": {"filename": str(out_path)}}
            )
            try:
                self._sock.sendall((cmd + "\n").encode("utf-8"))
                return True
            except OSError:
                return False

    def close(self) -> None:
        self._stop.set()
        self._thread.join(timeout=2.0)


def _parse_probe_report(result_path: Path) -> GuestProbeReport | None:
    """Parse the last valid JSON line written to `booth.finalize`.

    Reading from the end handles Pass 1 reboots cleanly if an earlier boot
    emitted partial output or trailing whitespace before shutting down.

    """
    if not result_path.exists():
        return None
    raw = result_path.read_text(encoding="utf-8", errors="replace").strip()
    for line in reversed(raw.splitlines()):
        try:
            data = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict):
            try:
                return GuestProbeReport.from_dict(data)
            except (KeyError, TypeError, ValueError):
                continue
    return None


def run_qemu_pass(
    *,
    disk: Path,
    snapshot: bool,
    offline: bool,
    timeout_sec: int,
    ram_mb: int,
    cpus: int,
    smbios_creds: dict[str, str],
    result_path: Path,
    serial_log: Path,
    screendump_path: Path,
    always_screendump: bool = False,
) -> QemuPassResult:
    """Boot a guest image headlessly under the booth hardware profile and
    collect results.

    Mirrors the booth QEMU hardware setup (`q35`, `virtio-gpu-pci`,
    `virtio-tablet-pci`, `virtio-net-pci`, and OVMF with `unit=1,snapshot=on`
    NVRAM in both passes so booting never relies on persisted NVRAM entries that
    are absent at booth runtime).

    Attaches temporary build-only channels: the `booth.finalize` virtio-serial port
    (which activates `booth-finalize.service` inside the guest and receives its JSON
    status), a serial console log, a QMP socket for reset counting and
    screendumps, and SMBIOS type 11 systemd credentials (finalize/smoke mode and for
    testing the locale/keymap).

    Enforces `timeout_sec` on the host side because guest `oneshot` units have
    no start timeout: a hung boot or emergency shell could otherwise stall
    indefinitely.

    On timeout, captures a QMP screendump before terminating QEMU

    """
    firmware = find_ovmf_firmware()
    accel_args = (
        ["-accel", "kvm", "-cpu", "host"]
        if os.access("/dev/kvm", os.R_OK | os.W_OK)
        else ["-accel", "tcg", "-cpu", "max"]
    )

    if result_path.exists():
        result_path.unlink()

    with tempfile.TemporaryDirectory(prefix="booth-finalize-qmp-") as qmp_dir:
        qmp_sock = Path(qmp_dir) / "qmp.sock"
        drive_opts = f"file={disk},format=qcow2,if=virtio,discard=unmap"
        if snapshot:
            drive_opts += ",snapshot=on"
        netdev_opts = "user,id=net0,restrict=on" if offline else "user,id=net0"

        cmd = [
            "qemu-system-x86_64",
            "-machine",
            "q35",
            *accel_args,
            "-smp",
            str(cpus),
            "-m",
            str(ram_mb),
            "-nodefaults",
            "-audio",
            "none",
            "-display",
            "none",
            "-drive",
            f"if=pflash,unit=0,format={firmware.code_format},readonly=on,file={firmware.code_path}",
            "-drive",
            f"if=pflash,unit=1,format={firmware.vars_format},snapshot=on,file={firmware.vars_path}",
            "-drive",
            drive_opts,
            "-device",
            "virtio-gpu-pci",
            "-device",
            "virtio-tablet-pci",
            "-netdev",
            netdev_opts,
            "-device",
            "virtio-net-pci,netdev=net0",
            "-device",
            "virtio-serial-pci",
            "-chardev",
            f"file,id=finalize,path={result_path}",
            "-device",
            "virtserialport,chardev=finalize,name=booth.finalize",
            "-serial",
            f"file:{serial_log}",
            "-qmp",
            f"unix:{qmp_sock},server=on,wait=off",
        ]
        for k, v in smbios_creds.items():
            cmd.extend(["-smbios", f"type=11,value=io.systemd.credential:{k}={v}"])

        qmp = QmpMonitor(qmp_sock)
        proc = subprocess.Popen(cmd)
        qmp.start()

        deadline = time.monotonic() + timeout_sec
        dumped = False
        timed_out = False
        try:
            while proc.poll() is None:
                if (
                    always_screendump
                    and not dumped
                    and result_path.exists()
                    and result_path.stat().st_size > 0
                ):
                    qmp.screendump(screendump_path)
                    dumped = True
                if time.monotonic() >= deadline:
                    timed_out = True
                    qmp.screendump(screendump_path)
                    time.sleep(1.0)
                    proc.terminate()
                    try:
                        proc.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait()
                    break
                time.sleep(0.5)
        finally:
            resets = qmp.resets
            qmp.close()

        exit_code = -1 if timed_out else (proc.returncode or 0)
        return QemuPassResult(
            report=_parse_probe_report(result_path),
            exit_code=exit_code,
            timed_out=timed_out,
            resets=resets,
        )


def copy_sparse(src: Path, dst: Path) -> None:
    subprocess.run(
        ["cp", "--reflink=auto", "--sparse=always", str(src), str(dst)], check=True
    )


def compact_qcow2(src: Path, dst: Path) -> None:
    tmp_dst = dst.with_suffix(".qcow2.tmp")
    subprocess.run(
        ["qemu-img", "convert", "-f", "qcow2", "-O", "qcow2", str(src), str(tmp_dst)],
        check=True,
    )
    tmp_dst.replace(dst)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input_qcow2", type=Path, help="Raw KIWI-built .qcow2 disk")
    parser.add_argument(
        "output_qcow2", type=Path, help="Finalized & compacted .qcow2 path"
    )
    parser.add_argument(
        "--log-dir",
        type=Path,
        required=True,
        help="Directory for logs, JSON reports, and failure screenshots",
    )
    parser.add_argument(
        "--finalize-timeout",
        type=int,
        default=900,
        help="Hard timeout (s) for Pass 1 finalization boot",
    )
    parser.add_argument(
        "--smoke-timeout",
        type=int,
        default=300,
        help="Hard timeout (s) for Pass 2 smoke test",
    )
    parser.add_argument("--ram", type=int, default=4096, help="Guest RAM in MiB")
    parser.add_argument("--cpus", type=int, default=4, help="Guest vCPU count")
    parser.add_argument(
        "--expect-flatpaks",
        action="store_true",
        help="Fail if Kalpa finalization finishes with 0 installed Flatpak apps",
    )
    args = parser.parse_args()

    if not args.input_qcow2.is_file():
        print(f"ERROR: Missing input image: {args.input_qcow2}", file=sys.stderr)
        return 1

    args.output_qcow2.parent.mkdir(parents=True, exist_ok=True)
    args.log_dir.mkdir(parents=True, exist_ok=True)

    # Pass 1: Write-through finalization on a working copy so failures never destroy the raw KIWI image
    with tempfile.TemporaryDirectory(
        prefix="booth-finalize-work-", dir=str(args.output_qcow2.parent)
    ) as work_dir:
        work_disk = Path(work_dir) / "finalize.qcow2"
        print(f"[finalize] Copying {args.input_qcow2} -> {work_disk}")
        copy_sparse(args.input_qcow2, work_disk)

        print(
            f"[finalize] Pass 1 (write-through finalization, timeout={args.finalize_timeout}s)..."
        )
        finalize = run_qemu_pass(
            disk=work_disk,
            snapshot=False,
            offline=False,
            timeout_sec=args.finalize_timeout,
            ram_mb=args.ram,
            cpus=args.cpus,
            smbios_creds={"booth.finalize_mode": "finalize"},
            result_path=args.log_dir / "finalize.json",
            serial_log=args.log_dir / "finalize-serial.log",
            screendump_path=args.log_dir / "finalize-failure.ppm",
        )
        print(f"[finalize] Pass 1 finished: {finalize}")

        if (
            finalize.timed_out
            or finalize.exit_code != 0
            or not finalize.report
            or not finalize.report.ok
        ):
            print(
                "ERROR: Pass 1 finalization failed; inspect logs in",
                args.log_dir,
                file=sys.stderr,
            )
            return 1
        if args.expect_flatpaks and finalize.report.flatpak_apps < 1:
            print(
                "ERROR: Expected pre-installed Flatpak apps on Kalpa, found 0",
                file=sys.stderr,
            )
            return 1

        print(f"[finalize] Compacting finalized image -> {args.output_qcow2}")
        compact_qcow2(work_disk, args.output_qcow2)

    # Pass 2: Booth-mode smoke test (snapshot=on, offline slirp, test SMBIOS locale/keymap)
    print(
        f"[finalize] Pass 2 (booth-mode snapshot=on smoke test, timeout={args.smoke_timeout}s)..."
    )
    smoke = run_qemu_pass(
        disk=args.output_qcow2,
        snapshot=True,
        offline=True,
        timeout_sec=args.smoke_timeout,
        ram_mb=args.ram,
        cpus=args.cpus,
        smbios_creds={
            "booth.finalize_mode": "smoke",
            "booth.locale": TEST_LOCALE,
            "booth.keymap": TEST_KEYMAP,
        },
        result_path=args.log_dir / "smoke.json",
        serial_log=args.log_dir / "smoke-serial.log",
        screendump_path=args.log_dir / "smoke.ppm",
        always_screendump=True,
    )
    print(f"[finalize] Pass 2 finished: {smoke}")

    errors: list[str] = []
    if smoke.timed_out:
        errors.append(f"smoke test timed out after {args.smoke_timeout}s")
    elif smoke.exit_code != 0:
        errors.append(f"non-zero QEMU exit ({smoke.exit_code})")
    if smoke.resets != 0:
        errors.append(f"unexpected guest reset(s): {smoke.resets}")
    if not smoke.report or not smoke.report.ok:
        errors.append(f"smoke probe reported failure: {smoke.report}")
    else:
        if smoke.report.failed_units:
            errors.append(f"failed systemd units: {list(smoke.report.failed_units)}")
        if smoke.report.locale != TEST_LOCALE:
            errors.append(f"expected locale {TEST_LOCALE}, got {smoke.report.locale}")
        if smoke.report.keymap != TEST_KEYMAP:
            errors.append(f"expected keymap {TEST_KEYMAP}, got {smoke.report.keymap}")

    if errors:
        print("ERROR: Pass 2 booth-mode smoke test failed:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    print(f"[finalize] SUCCESS: {args.output_qcow2}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
