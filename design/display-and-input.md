# Display, Input & Idle Timeout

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

- Sway config defines no functional keybindings, `focus_follows_mouse no`,
  and `mouse_warping none`.
- QEMU GTK hotkeys cannot be disabled in QEMU and stay active while the guest
  has keyboard focus (`Ctrl+Alt+F` leaves fullscreen, `Ctrl+Alt+M` exposes the
  menubar with Quit/Reset/Power Down, `Ctrl+Alt+G` grabs input, zoom keys
  crop the guest). Sway consumes them before QEMU sees them via `nop` bindings
  scoped to the audience keyboard:
  `bindsym --input-device=<kbd> Ctrl+Alt+<key> nop` for `f`, `m`, `g`, `q`,
  `plus`, `equal`, `minus`, `0`. `seat seat0 shortcuts_inhibitor disable`
  prevents a QEMU or guest keyboard grab from bypassing them.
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

## Hardware Discovery

The booth is hardware-agnostic: any DRM/KMS touchscreen, any larger big
screen/TV, and any USB keyboard/mouse pair work without hardware-specific
profiles. Hardware is discovered once and remembered, so restarts (e.g. after a
TV power-cycle) never need anyone at the booth.

### Saved Choice (`/var/lib/booth/state/hardware.json`)

- Written atomically only after an interactive prompt, and contains the
  touchscreen and TV outputs plus the audience keyboard and mouse
- Outputs are keyed by `make`/`model`/`serial` from `get_outputs`, falling back
  to the connector name when both outputs report identical values; inputs by
  their Sway `identifier`
- Used only if every saved device is present, otherwise discovery runs as if the
  file did not exist => deleting the file and restarting the container forces a
  new prompt.
- Headless and nested tests pre-fill this file instead of prompting.

### Outputs

1. Wait until exactly 2 outputs are reported by `swaymsg -t get_outputs -r`.
   Meanwhile all connected outputs show `output * bg
   /usr/share/booth/tv-not-connected.png fill` ("TV not connected" in large red
   letters) so a missing TV is obvious on the touchscreen
2. Use the saved choice if it matches
3. Otherwise determine physical screen area from EDID bytes 21–22 (width and
   height in cm) in `/sys/class/drm/card*-<name>/edid` (Sway IPC does not
   expose physical dimensions)
   - Smaller physical output = touchscreen (`<touch_output>`).
   - Larger physical output = big screen / TV (`<tv_output>`).
4. If either EDID reports `0` cm or an aspect ratio only, sizes tie, or EDID is
   absent, run the [interactive prompt](#interactive-prompt).
5. Cap the TV resolution so 4K displays do not overload guest software
   rendering: `output <tv_output> mode <WxH>` with the largest advertised mode
   no larger than `1920x1200` sharing the aspect ratio of the native mode
   (Sway's `current_mode` at startup); if none shares it, the largest mode
   within that bound; if none fits, the native mode is kept.
6. Subscribe to Sway's `output` IPC event. If the TV powers off or changes HDMI
   input (altering the output set), exit the container immediately so systemd
   restarts and prevents Sway from migrating `workspace vm` onto the
   touchscreen

### Inputs

1. Query `swaymsg -t get_inputs -r`.
2. **Touchscreen:** select all devices with `type == "touch"` plus any other
   interface sharing their `vendor:product` (some touchscreens also expose a
   pointer interface that would otherwise wake `swayidle`). Attach all to `seat
   touch` with `map_to_output <touch_output>`
3. **Audience keyboard & mouse:** use the saved choice if it matches. Otherwise
   ignore virtual/ACPI devices (`vendor == 0`, e.g. Power/Sleep buttons, Video
   Bus) and touchscreen `vendor:product` groups. Group remaining devices by
   `vendor:product` so multi-interface keyboards (Consumer/System Control) and
   wireless combo dongles count as one physical device.
   - **Unambiguous (normal booth boot):** 1–2 groups collectively provide at
     least one keyboard and one pointer -> attach all interfaces of those groups
     to `seat0` automatically with zero prompts.
   - **Duplicate identifiers:** Sway identifies inputs only by
     `vendor:product:name`. If identical duplicate keyboard identifiers exist,
     fail loudly (admin keyboards must be a different model from the audience
     keyboard, and should be plugged in after boot)
   - **Ambiguous (>1 real keyboard or mouse at startup):** run the
     [interactive prompt](#interactive-prompt).

### Interactive Prompt

Runs only when outputs or audience inputs remain unresolved, and resolves both
in one go. Temporary bindings report picks through Sway's IPC `binding` event
(`nop pick ...`), so no `/dev/input` read permission is needed:

1. **Keyboard step** (outputs or keyboard unresolved): the outputs show the
   pre-made `/usr/share/booth/prompt-1.png` and `prompt-2.png` (a large "1" /
   "2" with "Press the number shown on the touchscreen on the visitors'
   keyboard") via `output <name> bg`. Each candidate keyboard gets `bindsym
   --input-device=<kbd> <1|KP_1|2|KP_2> nop pick <kbd> <n>`. The pressed
   number identifies the touchscreen, and the device that pressed it the
   audience keyboard. A key press is used instead of a tap because touch
   coordinates span both outputs until `map_to_output` is set.
2. **Mouse step** (mouse unresolved): the TV shows
   `/usr/share/booth/prompt-mouse.png` ("Click with the visitors' mouse") and
   each candidate pointer gets `bindsym --whole-window --input-device=<ptr>
   button1 nop pick <ptr>`.
3. Remove the temporary bindings and write the saved choice

## Idle Timeout (TV Only)

- Both outputs stay awake permanently (`output * dpms on`); no `swaylock` or
  global screen blanking is ever used
- The touchscreen stays on `workspace kiosk` (Firefox) 100% of the time and is
  never affected by idle timeouts
- The teaser is a static image rendered by `swaybg` via `output <tv_output> bg
  <teaser.png> fill`, visible whenever no VM window covers the TV (no video
  player or idle-inhibitor conflicts)
- Idle ends the session so the next visitor never inherits the previous
  visitor's guest state (open browser sessions, typed data): `swayidle -w -S
  seat0 timeout <N> 'swaymsg "[app_id=\"^qemu\"] kill"'` asks QEMU to close,
  QEMU quits, and the guest exit watcher returns the TV to the teaser
- After every launch and reset the backend runs `swaymsg seat seat0 cursor move
  0 0`, which Sway counts as `seat0` activity. This restarts the idle timer so
  a VM launched from the touchscreen gets the full `<N>` seconds and is ended
  even if the audience keyboard and mouse are never touched
