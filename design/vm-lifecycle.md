# VM Lifecycle & Guest Images

## Direct QEMU Execution

VMs are launched directly by the Python backend via `qemu-system-x86_64`

- **Display:** native QEMU GTK backend (`-display
  gtk,full-screen=on,show-menubar=off,show-tabs=off`). Plain
  `gtk_window_fullscreen()` obeys Sway's `assign [app_id="^qemu"] workspace vm`
  without spawning windows on the touchscreen. Window closing stays enabled so
  the idle timeout can end the session via Sway's `kill`; visitors cannot
  close the window (no title bars, no closing keybindings), and QEMU's own
  hotkeys are blocked in Sway (see `display-and-input.md`). Optional `gl=on`
  with `virtio-vga-gl` if hardware verification shows 2D `virtio-gpu-pci` is
  sluggish

- **Hardware profile (sized for 16 GB host worst case):**
  - `-machine q35`, `-accel kvm`, `-cpu host` (falls back to `-accel tcg -cpu max` in non-KVM CI).
  - Default `4096 MiB` RAM, `4` vCPUs
  - `-nodefaults -monitor none -serial none -audio none`
  - `-device virtio-gpu-pci` (or `virtio-vga-gl`) and `-device
    virtio-tablet-pci` (absolute pointer)
  - `-netdev user,id=net0 -device virtio-net-pci,netdev=net0` (user-mode slirp
    networking; zero host bridge/NAT/firewall setup)
- **UEFI firmware:** discovered at startup from
  `/usr/share/qemu/firmware/*.json` (first `x86_64` `pc-q35-*` split non-SMM,
  non-Secure-Boot flash descriptor with `nvram-template`; per QEMU's firmware
  schema, an omitted `mapping.mode` defaults to `split`). Both pflash drives
  pass the descriptor's explicit `format`: code is mounted
  `unit=0,readonly=on`, and the vars template is opened with `unit=1,snapshot=on`
  so QEMU creates and unlinks the ephemeral NVRAM overlay in `TMPDIR` with no
  per-launch temp copy or cleanup.
- **Immutable base disks:** base `.qcow2` images under `/var/lib/booth/images/`
  are mounted read-only. QEMU opens the disk with `-drive
  file=<path>,format=qcow2,if=virtio,snapshot=on`, creating a temporary overlay
  in `TMPDIR` (`/var/tmp`) and immediately unlinking it (`BDRV_O_TEMPORARY`) so
  even `SIGKILL` leaks no disk files

## State Machine & Concurrency

Backend VM state is a single `active_flavor_id: str | None` plus the active
`(generation, Popen)` pair, guarded by a non-blocking `threading.Lock`:

- Concurrent `launch` or `reset` requests while a transition is in progress
  return HTTP `409 Conflict`
- **Launch (`POST /api/launch/<id>`):** terminate any running QEMU process and
  wait for exit, switch `seat0` to `workspace vm`, spawn new QEMU with
  incremented `generation`, update `active_flavor_id`, and restart the idle
  timer with `swaymsg seat seat0 cursor move 0 0`
- **Reset (`POST /api/reset`):** restarts the currently active
  `active_flavor_id` with a fresh `snapshot=on` session, like a launch
- **Guest exit watcher:** a waiter thread blocks on `proc.wait()` (guest
  shutdown, idle timeout, or crash). Under the lock, it clears
  `active_flavor_id` and runs `swaymsg workspace teaser` **only if**
  `generation` still matches the current launch (preventing a stopped VM from
  clobbering its replacement)

## Guest Images (`images/`)

Guest images are built with KIWI so all distributions (Tumbleweed GNOME/KDE,
Slowroll, Leap, Kalpa, MicroOS) share one reproducible pipeline producing UEFI
GPT `.qcow2` disks

### Booth Baseline Baked into Every Image

Because every launch boots on a fresh `snapshot=on` overlay, every built image
goes through a one-time **bake step** (single write-through boot to complete
first-boot setup, OEM resize, and welcome wizards, then shut down and marked
immutable).

Required guest configuration:
- Pre-created autologin `demo` user matching the booth keyboard layout and
  locale.
- GRUB timeout set to `0`.
- Guest screen lock, idle suspend, and display blanking **disabled** (host
  `swayidle` handles idle via the TV teaser without exposing a guest lock
  screen).
- Background update and maintenance timers disabled
  (`transactional-update.timer`, PackageKit, GNOME Software auto-updates, KDE
  Discover notifier, `btrfsmaintenance`, `snapper-timeline.timer`) so background
  updates do not consume CPU or bloat the ephemeral overlay.
