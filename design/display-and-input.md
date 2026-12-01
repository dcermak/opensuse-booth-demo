# Display, Input & Idle Teaser

## Two-Seat Sway Model

Sway executes all IPC commands (`swaymsg`) against `seat0` and determines each
output's active workspace from `seat0`. Putting the audience input pair on
`seat0` lets `swayidle` and the backend control TV workspace focus directly.

| Seat | Fallback | Devices | Role |
| --- | --- | --- | --- |
| `seat0` | `false` | Audience keyboard + mouse only | Controls the VM on the TV; watched by `swayidle -S seat0` |
| `seat touch` | `true` | Touchscreen (+ companion interfaces) and all other / newly plugged devices | Operates Firefox Kiosk; absorbs admin keyboards |

Both `seat touch fallback true` and `seat seat0 fallback false` are set
explicitly (setting `fallback` on any seat disables Sway's implicit `seat0`
fallback).

### Input Isolation & Focus Rules

- Sway config defines zero keybindings (`bindsym` empty), `focus_follows_mouse
  no`, and `mouse_warping none`.
- Audience keyboard: `input <id> xkb_options srvrkeys:none`. Because wlroots
  triggers VT switches on `XF86Switch_VT_*` keysyms per device, this blocks
  `Ctrl+Alt+Fn` for the audience keyboard while leaving any admin keyboard on
  `seat touch` with its default keymap able to switch to `tty2`
- Audience mouse: `input <id> map_to_output <tv_output>` fixes relative pointer
  motion to the TV so it cannot cross onto Firefox.
- Touchscreen: `input <id> map_to_output <touch_output>` maps absolute
  coordinates strictly to the touchscreen output instead of spanning both
  displays
- Startup focus: after Firefox maps on `workspace kiosk`, the supervisor
  immediately switches `seat0` to `workspace teaser` (and to `workspace vm`
  before starting QEMU) so new-window focus propagation never leaves `seat0`
  typing into Firefox

## Stateless Hardware Discovery

The booth is hardware-agnostic: any DRM/KMS touchscreen, any larger big
screen/TV, and any USB keyboard/mouse pair work without hardware-specific
profiles. Hardware is discovered fresh on every startup

### Outputs

1. Wait until exactly 2 outputs are reported by `swaymsg -t get_outputs -r`.
2. Determine physical screen area from EDID bytes 21–22 (width and height in cm)
   in `/sys/class/drm/card*-<name>/edid` (Sway IPC does not expose physical
   dimensions)
   - Smaller physical output = touchscreen (`<touch_output>`).
   - Larger physical output = big screen / TV (`<tv_output>`, pinned to
     `1920x1080` or `1920x1200` (depending on screen size) via `output
     <tv_output> mode 1920x1080` so 4K displays do not overload guest software
     rendering).
3. If either EDID reports `0` cm, sizes tie, or EDID is absent (nested/headless
   tests), require explicit `TOUCH_OUTPUT` / `TV_OUTPUT` environment overrides
   and fail fast if unset.
4. Subscribe to Sway's `output` IPC event. If the TV powers off or changes HDMI
   input (altering the output set), exit the container immediately so systemd
   restarts and prevents Sway from migrating `workspace vm` onto the
   touchscreen

### Inputs

1. Query `swaymsg -t get_inputs -r`.
2. **Touchscreen:** select all devices with `type == "touch"` plus any other
   interface sharing their `vendor:product` (some touchscreens also expose a
   pointer interface that would otherwise wake `swayidle`). Attach all to `seat
   touch` with `map_to_output <touch_output>`
3. **Audience keyboard & mouse:** ignore virtual/ACPI devices (`vendor == 0`,
   e.g. Power/Sleep buttons, Video Bus) and touchscreen `vendor:product`
   groups. Group remaining devices by `vendor:product` so multi-interface
   keyboards (Consumer/System Control) and wireless combo dongles count as one
   physical device.
   - **Unambiguous (normal booth boot):** 1–2 groups collectively provide at
     least one keyboard and one pointer -> attach all interfaces of those groups
     to `seat0` automatically with zero prompts.
   - **Duplicate identifiers:** Sway identifies inputs only by
     `vendor:product:name`. If identical duplicate keyboard identifiers exist,
     fail loudly (admin keyboards must be a different model from the audience
     keyboard, and should be plugged in after boot)
   - **Ambiguous (>1 real keyboard or mouse at startup):** show a prompt
     background on `<tv_output>` and register temporary `bindsym
     --input-device=<id> ... nop pick <id>` bindings (with `--whole-window` for
     pointers), listening for Sway's IPC `binding` event to identify the
     audience keyboard and mouse without needing `/dev/input` read permissions

## Idle Teaser (TV Only)

- Both outputs stay awake permanently (`output * dpms on`); no `swaylock` or
  global screen blanking is ever used
- The touchscreen stays on `workspace kiosk` (Firefox) 100% of the time and is
  never affected by idle timeouts
- The teaser is a static image rendered by `swaybg` via `output <tv_output> bg
  <teaser.png> fill` on empty `workspace teaser` (no video player or
  idle-inhibitor conflicts)
- `swayidle -w -S seat0`:
  - `timeout <N> "swaymsg workspace teaser"` — switches only the TV to the
    teaser while the VM keeps running.
  - `resume 'swaymsg "[app_id=\"^qemu\"] focus"'` — returns the TV to the
    running VM on audience input (no-op when idle).
- Known edge case: launching a VM from the touchscreen without subsequent
  `seat0` activity does not re-arm `swayidle` until audience input occurs once.
