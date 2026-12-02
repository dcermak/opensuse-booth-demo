# Pre-Verification Step

## Prerequisites

Prepare one finalized UEFI qcow2 image (for example, convert an upstream
Tumbleweed OEM `.raw` image with `qemu-img convert -f raw -O qcow2` and boot it
once write-through to finish first-boot setup)

## Check 1: Nested 2-Output Test (Laptop / Wayland Desktop)

```bash
scripts/verify/verify-nested.sh /path/to/tumbleweed.qcow2
# Optional: compare 3D acceleration
scripts/verify/verify-nested.sh --no-build --gl /path/to/tumbleweed.qcow2
```

Confirm:
- Firefox kiosk stays on `WL-1`; QEMU GTK fullscreen stays strictly on `WL-2`
  (nothing leaks onto `WL-1`)
- `Ctrl+Alt+F2` goes into the guest; `Ctrl+Alt+F/M/G/Q/=/+/-/0` do nothing (QEMU
  GTK hotkeys are blocked)
- 2D `virtio-gpu` responsiveness is acceptable (or note that `--gl` is
  required)
- After 15s idle, the VM is closed and `WL-2` shows the dark-blue teaser while
  `WL-1` stays on Firefox

The output assignment is pre-filled in a temporary `hardware.json`, so no prompt
appears

## Check 2: Real Booth Hardware (MicroOS + `seatd-systemd`)

Connect any DRM/KMS touchscreen, a larger big screen/TV, an audience keyboard +
mouse, and a second (admin) keyboard of a different model:

```bash
scripts/verify/verify-hardware.sh /path/to/tumbleweed.qcow2
```

The hardware choice is saved in `/var/lib/booth/state/hardware.json` (override
with `STATE_DIR`); delete it to get the interactive prompt again. A change of
the connected outputs restarts the container after 3 seconds (as the Quadlet)

Confirm:
- If EDID or the input devices are ambiguous: the outputs show a large "1" and
  "2"; pressing the number shown on the touchscreen on the audience keyboard,
  then clicking the audience mouse, completes the setup.
- Audience keyboard (`seat0`) types straight into the VM without clicking;
  `Ctrl+Alt+F2` does not switch host VT; `Ctrl+Alt+F/M/G/Q/=/+/-/0` do nothing.
- Admin keyboard (fallback `seat touch`) switches to `tty2` via `Ctrl+Alt+F2`,
  and `Ctrl+Alt+F1` returns cleanly with rendering and input intact.
- Tapping all 4 corners of the touchscreen toggles only the 4 Firefox buttons
  and never moves the big-screen cursor.
- Audience mouse is clamped to the big screen and cannot reach the touchscreen.
- After 15s without audience input, the VM is closed and only the TV shows the
  teaser; touch input does not prevent this.
- Power-cycling the TV shows "TV not connected" on the touchscreen until the TV
  is back; the session then restarts without a prompt.

## Capture Real Hardware Fixtures

While Check 2 is running, capture real device outputs from SSH for integration tests:

```bash
scripts/verify/capture-fixtures.sh
```
