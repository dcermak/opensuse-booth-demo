"""Direct QEMU execution and generation-guarded VM lifecycle state machine."""

from __future__ import annotations

import contextlib
import os
import subprocess
import threading
from collections.abc import Callable
from typing import Any

from booth.config import BoothConfig, FlavorConfig
from booth.firmware import OvmfFirmware


class VmBusyError(RuntimeError):
    """Raised when a launch or reset overlaps an in-progress VM transition."""


class UnknownFlavorError(KeyError):
    """Raised when an unknown flavor id is requested."""


class NoActiveVmError(RuntimeError):
    """Raised when reset is requested while no VM is active."""


def build_qemu_command(
    flavor: FlavorConfig,
    config: BoothConfig,
    firmware: OvmfFirmware,
    *,
    kvm: bool | None = None,
) -> list[str]:
    """Build the qemu-system-x86_64 argv for an immutable snapshot=on booth launch."""
    use_kvm = os.access("/dev/kvm", os.R_OK | os.W_OK) if kvm is None else kvm
    accel_args = (
        ["-accel", "kvm", "-cpu", "host"]
        if use_kvm
        else ["-accel", "tcg", "-cpu", "max"]
    )
    display_opt = "gtk,full-screen=on,show-menubar=off,show-tabs=off"
    gpu_dev = "virtio-vga"
    if config.vm.gl:
        display_opt += ",gl=on"
        gpu_dev = "virtio-vga-gl"

    return [
        "qemu-system-x86_64",
        "-machine",
        "q35",
        *accel_args,
        "-smp",
        str(config.vm.cpus),
        "-m",
        str(config.vm.ram_mb),
        "-nodefaults",
        "-monitor",
        "none",
        "-serial",
        "none",
        "-audio",
        "none",
        "-drive",
        f"if=pflash,unit=0,format={firmware.code_format},readonly=on,file={firmware.code_path}",
        "-drive",
        f"if=pflash,unit=1,format={firmware.vars_format},snapshot=on,file={firmware.vars_path}",
        "-drive",
        f"file={flavor.image},format=qcow2,if=virtio,snapshot=on",
        "-device",
        gpu_dev,
        "-device",
        "virtio-tablet-pci",
        "-netdev",
        "user,id=net0",
        "-device",
        "virtio-net-pci,netdev=net0,romfile=",
        "-smbios",
        f"type=11,value=io.systemd.credential:booth.locale={config.guest.locale}",
        "-smbios",
        f"type=11,value=io.systemd.credential:booth.keymap={config.guest.keymap}",
        "-display",
        display_opt,
    ]


def stop_process(proc: subprocess.Popen[Any] | None, timeout: float = 5.0) -> None:
    """Terminate a subprocess cleanly, escalating to SIGKILL on timeout."""
    if proc is None or proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()


class VmManager:
    """Thread-safe single-VM lifecycle supervisor guarded by a non-blocking lock."""

    def __init__(
        self,
        config: BoothConfig,
        *,
        spawn_fn: Callable[[FlavorConfig], subprocess.Popen[Any]],
        on_vm_start: Callable[[], None] = lambda: None,
        on_vm_exit: Callable[[], None] = lambda: None,
    ) -> None:
        self._config = config
        self._flavors = config.flavors_by_id
        self._spawn_fn = spawn_fn
        self._on_vm_start = on_vm_start
        self._on_vm_exit = on_vm_exit
        self._lock = threading.Lock()
        self._active_flavor_id: str | None = None
        self._proc: subprocess.Popen[Any] | None = None
        self._generation = 0

    def status(self) -> dict[str, str | None]:
        active_id = self._active_flavor_id
        if active_id is None:
            return {"active_id": None, "active_name": None}
        return {
            "active_id": active_id,
            "active_name": self._config.flavor_display_name(active_id),
        }

    def launch(self, flavor_id: str) -> dict[str, str | None]:
        flavor = self._flavors.get(flavor_id)
        if flavor is None:
            raise UnknownFlavorError(flavor_id)
        if not self._lock.acquire(blocking=False):
            raise VmBusyError("VM transition already in progress")
        try:
            return self._start_locked(flavor)
        finally:
            self._lock.release()

    def reset(self) -> dict[str, str | None]:
        if not self._lock.acquire(blocking=False):
            raise VmBusyError("VM transition already in progress")
        try:
            if self._active_flavor_id is None:
                raise NoActiveVmError("No active VM to reset")
            flavor = self._flavors[self._active_flavor_id]
            return self._start_locked(flavor)
        finally:
            self._lock.release()

    def shutdown(self) -> None:
        with self._lock:
            self._generation += 1
            proc = self._proc
            self._proc = None
            self._active_flavor_id = None
            stop_process(proc)

    def _start_locked(self, flavor: FlavorConfig) -> dict[str, str | None]:
        stop_process(self._proc)
        self._proc = None
        self._active_flavor_id = None
        self._on_vm_start()

        self._generation += 1
        gen = self._generation
        proc = self._spawn_fn(flavor)
        self._proc = proc
        self._active_flavor_id = flavor.id

        threading.Thread(
            target=self._watch_exit,
            args=(gen, proc),
            daemon=True,
        ).start()
        return self.status()

    def _watch_exit(self, gen: int, proc: subprocess.Popen[Any]) -> None:
        proc.wait()
        with self._lock:
            # Ignore exits from VMs that have already been replaced or shut down.
            if self._generation != gen:
                return
            self._proc = None
            self._active_flavor_id = None
            with contextlib.suppress(Exception):
                self._on_vm_exit()
