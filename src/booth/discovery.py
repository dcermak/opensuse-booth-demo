"""Stateless display/input discovery, saved hardware choice, and Sway seat setup."""

from __future__ import annotations

import json
import os
import re
import time
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import NotRequired, TypedDict, cast

from booth.sway import SwayClient, SwayInput, SwayOutput, sway_quote

DEFAULT_STATE_PATH = Path("/var/lib/booth/state/hardware.json")
DEFAULT_IMAGES_DIR = Path("/usr/share/booth")
QEMU_HOTKEYS = ("f", "m", "g", "q", "plus", "equal", "minus", "0")
MAX_TV_WIDTH = 1920
MAX_TV_HEIGHT = 1200
TOUCH_BG = "'#173f4f' solid_color"

_INPUT_SUFFIX_RE = re.compile(r"/input\d+$")


class DiscoveryError(RuntimeError):
    """Raised when required booth hardware cannot be resolved safely."""


class SavedOutputEntry(TypedDict):
    make: NotRequired[str | None]
    model: NotRequired[str | None]
    serial: NotRequired[str | None]
    name: NotRequired[str]


class SavedHardwareData(TypedDict):
    touch_output: SavedOutputEntry
    tv_output: SavedOutputEntry
    keyboard: NotRequired[str]
    mouse: NotRequired[str]


@dataclass(frozen=True)
class SavedHardware:
    touch_output: str
    tv_output: str
    keyboard: str | None
    mouse: str | None


@dataclass(frozen=True)
class SysfsDeviceKey:
    vendor: int
    product: int
    name: str


@dataclass(frozen=True)
class SysfsPhysicalLocation:
    phys_base: str
    uniq: str


@dataclass(frozen=True)
class InputClassification:
    touch_devs: list[SwayInput]
    groups: dict[tuple[int, int], list[SwayInput]]
    candidates: list[SwayInput]
    audience_vps: set[tuple[int, int]] | None
    audience: list[SwayInput]


@dataclass(frozen=True)
class DiscoveredDisplays:
    touch_output: str
    tv_output: str


@dataclass(frozen=True)
class KeyboardPromptSelection:
    touch_output: str
    tv_output: str
    keyboard_id: str


def _mms(
    output: SwayOutput | SavedOutputEntry,
) -> tuple[str | None, str | None, str | None]:
    return (output.get("make"), output.get("model"), output.get("serial"))


def _vp(device: SwayInput) -> tuple[int, int]:
    return (int(device.get("vendor", 0)), int(device.get("product", 0)))


def unique_ids(devices: Sequence[SwayInput], kind: str | None = None) -> list[str]:
    return list(
        dict.fromkeys(
            d["identifier"] for d in devices if kind is None or d.get("type") == kind
        )
    )


def parse_edid_area(data: bytes) -> int | None:
    """Return physical area in cm^2 from EDID bytes 21-22, or None if invalid."""
    if len(data) < 23 or data[21] == 0 or data[22] == 0:
        return None
    return int(data[21]) * int(data[22])


def read_edid_area(
    output_name: str,
    drm_dir: Path = Path("/sys/class/drm"),
) -> int | None:
    for path in sorted(drm_dir.glob(f"card*-{output_name}/edid")):
        try:
            data = path.read_bytes()
        except OSError:
            continue
        area = parse_edid_area(data)
        if area is not None:
            return area
    return None


def resolve_outputs_by_edid(
    outputs: Sequence[SwayOutput],
    edid_area_fn: Callable[[str], int | None] = read_edid_area,
) -> tuple[str, str] | None:
    """Return (touch_output, tv_output) from EDID areas, or None if ambiguous."""
    if len(outputs) != 2:
        return None
    measured: list[tuple[int, str]] = []
    for output in outputs:
        area = edid_area_fn(output["name"])
        if area is None:
            return None
        measured.append((area, output["name"]))
    measured.sort()
    if measured[0][0] == measured[1][0]:
        return None
    return measured[0][1], measured[1][1]


def suggest_new_tv_mode(
    output: SwayOutput,
    *,
    max_w: int = MAX_TV_WIDTH,
    max_h: int = MAX_TV_HEIGHT,
) -> tuple[int, int] | None:
    """Suggest a capped (width, height) mode <= max_w x max_h, or None if unchanged."""
    cur = output.get("current_mode")
    if not cur:
        return None
    nw, nh = cur["width"], cur["height"]
    fits = [
        m
        for m in output.get("modes", ())
        if m["width"] <= max_w and m["height"] <= max_h
    ]
    if not nw or not nh or not fits:
        return None
    same_aspect = [m for m in fits if m["width"] * nh == m["height"] * nw]
    best = max(
        same_aspect or fits,
        key=lambda m: (m["width"] * m["height"], m.get("refresh", 0)),
    )
    target = (int(best["width"]), int(best["height"]))
    if target == (int(nw), int(nh)):
        return None
    return target


def _output_matches(
    entry: SavedOutputEntry,
    output: SwayOutput,
    outputs: Sequence[SwayOutput],
) -> bool:
    """Check whether a saved output entry identifies ``output``.

    Matches by ``(make, model, serial)``, falling back to connector ``name``
    when multiple live outputs report identical identity fields.
    """
    if sum(_mms(o) == _mms(output) for o in outputs) > 1:
        return entry.get("name") == output.get("name")
    return _mms(entry) == _mms(output)


def match_saved_hardware(
    saved: SavedHardwareData,
    outputs: Sequence[SwayOutput],
    inputs: Sequence[SwayInput],
) -> SavedHardware | None:
    """Resolve saved hardware against current devices.

    Returns ``None`` if any saved output or input device is missing or cannot
    be matched to a unique live output.
    """
    names: list[str] = []
    for entry in (saved.get("touch_output"), saved.get("tv_output")):
        if not isinstance(entry, dict):
            return None
        hits = [o["name"] for o in outputs if _output_matches(entry, o, outputs)]
        if len(hits) != 1:
            return None
        names.append(hits[0])

    if names[0] == names[1]:
        return None

    ids = {i["identifier"] for i in inputs}
    kbd = saved.get("keyboard")
    mouse = saved.get("mouse")
    if (kbd and kbd not in ids) or (mouse and mouse not in ids):
        return None

    return SavedHardware(
        touch_output=names[0],
        tv_output=names[1],
        keyboard=str(kbd) if kbd else None,
        mouse=str(mouse) if mouse else None,
    )


def load_saved_hardware(
    state_path: Path,
    outputs: Sequence[SwayOutput],
    inputs: Sequence[SwayInput],
) -> SavedHardware | None:
    try:
        raw: object = json.loads(state_path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return None
    if not isinstance(raw, dict):
        return None
    return match_saved_hardware(cast(SavedHardwareData, raw), outputs, inputs)


def build_saved_hardware(
    outputs: Sequence[SwayOutput],
    touch: str,
    tv: str,
    kbd: str | None,
    mouse: str | None,
) -> SavedHardwareData:
    by_name = {o["name"]: o for o in outputs}

    def _entry(name: str) -> SavedOutputEntry:
        make, model, serial = _mms(by_name[name])
        return {"make": make, "model": model, "serial": serial, "name": name}

    data: SavedHardwareData = {
        "touch_output": _entry(touch),
        "tv_output": _entry(tv),
    }
    if kbd:
        data["keyboard"] = kbd
    if mouse:
        data["mouse"] = mouse
    return data


def write_saved_hardware(state_path: Path, data: SavedHardwareData) -> None:
    """Atomically write the saved hardware JSON mapping to disk at ``state_path``."""
    state_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = state_path.with_name(state_path.name + ".tmp")
    tmp_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp_path, state_path)


def read_sysfs_physical_devices(
    sysfs_input_dir: Path = Path("/sys/class/input"),
) -> dict[SysfsDeviceKey, set[SysfsPhysicalLocation]]:
    """Group kernel input nodes by device model to count distinct physical devices.

    Sway identifies inputs only by ``vendor:product:name``, so one physical
    keyboard exposing multiple HID interfaces (e.g. keyboard + consumer control)
    shares the same identifier as two identical physical keyboards plugged into
    different USB ports. Stripping the per-interface ``/inputN`` suffix from
    sysfs ``phys`` and pairing with ``uniq`` collapses interfaces of one device
    into a single ``SysfsPhysicalLocation``.

    """
    devs: dict[SysfsDeviceKey, set[SysfsPhysicalLocation]] = {}
    for path in sorted(sysfs_input_dir.glob("input*")):
        try:
            vendor = int(
                (path / "id" / "vendor").read_text(encoding="utf-8").strip(), 16
            )
            product = int(
                (path / "id" / "product").read_text(encoding="utf-8").strip(), 16
            )
            name = (path / "name").read_text(encoding="utf-8").strip()
            phys = (path / "phys").read_text(encoding="utf-8").strip()
            uniq = (path / "uniq").read_text(encoding="utf-8").strip()
        except (OSError, ValueError):
            continue
        key = SysfsDeviceKey(vendor=vendor, product=product, name=name)
        loc = SysfsPhysicalLocation(
            phys_base=_INPUT_SUFFIX_RE.sub("", phys),
            uniq=uniq,
        )
        devs.setdefault(key, set()).add(loc)
    return devs


def classify_inputs(
    inputs: Sequence[SwayInput],
    *,
    saved_keyboard: str | None = None,
    saved_mouse: str | None = None,
    sysfs_devices_fn: Callable[
        [], dict[SysfsDeviceKey, set[SysfsPhysicalLocation]]
    ] = read_sysfs_physical_devices,
) -> InputClassification:
    """Partition inputs into touchscreen devices and audience candidates."""
    touch_vps = {_vp(i) for i in inputs if i.get("type") == "touch"}
    touch_devs = [
        i
        for i in inputs
        if i.get("type") == "touch" or (_vp(i) in touch_vps and _vp(i)[0] != 0)
    ]

    groups: dict[tuple[int, int], list[SwayInput]] = {}
    for dev in inputs:
        dev_vp = _vp(dev)
        if dev_vp[0] != 0 and dev_vp not in touch_vps:
            groups.setdefault(dev_vp, []).append(dev)

    candidates = [dev for devs in groups.values() for dev in devs]
    kbd_counts = Counter(
        d["identifier"] for d in candidates if d.get("type") == "keyboard"
    )
    if any(count > 1 for count in kbd_counts.values()):
        phys_devs = sysfs_devices_fn()
        for dev in candidates:
            if dev.get("type") == "keyboard" and kbd_counts[dev["identifier"]] > 1:
                key = SysfsDeviceKey(
                    vendor=int(dev.get("vendor", 0)),
                    product=int(dev.get("product", 0)),
                    name=str(dev.get("name", "")),
                )
                if len(phys_devs.get(key, ())) > 1:
                    raise DiscoveryError(
                        "Identical physical keyboard identifiers found: admin "
                        "keyboards must be a different model than the audience "
                        "keyboard and plugged in after boot"
                    )

    kbd_groups = {
        g
        for g, devs in groups.items()
        if any(d.get("type") == "keyboard" for d in devs)
    }
    has_kbd = bool(unique_ids(candidates, "keyboard"))
    has_ptr = bool(unique_ids(candidates, "pointer"))
    by_id = {d["identifier"]: d for d in inputs}

    if (
        saved_keyboard
        and saved_mouse
        and saved_keyboard in by_id
        and saved_mouse in by_id
    ):
        audience_vps: set[tuple[int, int]] | None = {
            _vp(by_id[saved_keyboard]),
            _vp(by_id[saved_mouse]),
        }
    elif (
        has_kbd
        and has_ptr
        and (len(groups) == 1 or (len(groups) == 2 and len(kbd_groups) == 1))
    ):
        audience_vps = set(groups)
    elif has_kbd and has_ptr:
        audience_vps = None
    else:
        raise DiscoveryError("Audience keyboard and mouse not found")

    audience = [dev for g in (audience_vps or ()) for dev in groups.get(g, ())]
    return InputClassification(
        touch_devs=touch_devs,
        groups=groups,
        candidates=candidates,
        audience_vps=audience_vps,
        audience=audience,
    )


def pick_representative_mouse(
    audience_devices: Sequence[SwayInput],
    keyboard_id: str | None,
) -> str | None:
    """Pick the pointer identifier representing the visitors' ("audience") mouse.

    ``audience_devices`` comes from ``InputClassification.audience`` (the
    visitors' input devices assigned to ``seat0`` for the VM, as opposed to the
    touchscreen or admin keyboards on ``seat touch``). ``keyboard_id`` is the
    Sway identifier of the selected audience keyboard.

    Prefers a pointer from a different ``vendor:product`` group than the
    keyboard so keyboards that also expose a companion pointer interface do not
    mask the real mouse.
    """
    kbd_vp: tuple[int, int] | None = None
    if keyboard_id is not None:
        for dev in audience_devices:
            if dev["identifier"] == keyboard_id:
                kbd_vp = _vp(dev)
                break

    pointers = [d for d in audience_devices if d.get("type") == "pointer"]
    if kbd_vp is not None:
        for ptr in pointers:
            if _vp(ptr) != kbd_vp:
                return ptr["identifier"]
    return pointers[0]["identifier"] if pointers else None


def _show_waiting_bg_and_wait_for_two_outputs(
    sway: SwayClient,
    images_dir: Path,
    poll_interval: float = 0.5,
) -> tuple[SwayOutput, SwayOutput]:
    """Show ``tv-not-connected.png`` on all outputs until two outputs are present."""
    sway.command(
        f"output * bg {sway_quote(str(images_dir / 'tv-not-connected.png'))} fill"
    )
    while True:
        outputs = sway.get_outputs()
        if len(outputs) == 2:
            first, second = sorted(outputs, key=lambda o: o["name"])
            return first, second
        time.sleep(poll_interval)


def _run_pick_prompt(
    sway: SwayClient,
    backgrounds: dict[str, str],
    bindings: list[tuple[str, str]],
) -> list[str]:
    """Show prompt backgrounds and return payload tokens of the first pick."""
    expected = {f"nop {payload}" for _, payload in bindings}
    for name, bg in backgrounds.items():
        sway.command(f"output {sway_quote(name)} bg {bg}")

    with sway.subscribe(["binding"]) as events:
        try:
            for trigger, payload in bindings:
                sway.command(f"bindsym {trigger} nop {payload}")
            for event in events:
                command = event.get("binding", {}).get("command", "")
                if command in expected:
                    return command.split()[2:]
            raise DiscoveryError("Sway binding subscription ended unexpectedly")
        finally:
            for trigger, _ in bindings:
                sway.command(f"unbindsym {trigger}")


def _keyboard_prompt_step(
    sway: SwayClient,
    outputs: tuple[SwayOutput, SwayOutput],
    keyboards: list[str],
    images_dir: Path,
) -> KeyboardPromptSelection:
    """Prompt on both displays for a number key and resolve touch, TV, and keyboard.

    Displays ``prompt-1.png`` and ``prompt-2.png`` on the two outputs and binds
    ``1``/``KP_1``/``2``/``KP_2`` on each candidate keyboard. The pressed number
    identifies the touchscreen output, the other output becomes the TV, and the
    source device becomes the audience keyboard.

    """
    if not keyboards:
        raise DiscoveryError("No keyboard available to answer the prompt")
    backgrounds = {
        o["name"]: f"{sway_quote(str(images_dir / f'prompt-{n}.png'))} fill"
        for n, o in enumerate(outputs, 1)
    }
    bindings = [
        (f"--input-device={sway_quote(kbd)} {key}", f"pick {idx} {n}")
        for idx, kbd in enumerate(keyboards)
        for n in (1, 2)
        for key in (str(n), f"KP_{n}")
    ]
    idx_str, n_str = _run_pick_prompt(sway, backgrounds, bindings)
    kbd = keyboards[int(idx_str)]
    n = int(n_str)
    return KeyboardPromptSelection(
        touch_output=outputs[n - 1]["name"],
        tv_output=outputs[2 - n]["name"],
        keyboard_id=kbd,
    )


def _mouse_prompt_step(
    sway: SwayClient,
    touch: str,
    tv: str,
    pointers: list[str],
    images_dir: Path,
) -> str:
    """Prompt on the TV output for a click and return the clicked pointer identifier."""
    if not pointers:
        raise DiscoveryError("No pointer available to answer the prompt")
    backgrounds = {
        touch: TOUCH_BG,
        tv: f"{sway_quote(str(images_dir / 'prompt-mouse.png'))} fill",
    }
    bindings = [
        (f"--whole-window --input-device={sway_quote(ptr)} button1", f"pick {idx}")
        for idx, ptr in enumerate(pointers)
    ]
    idx_str = _run_pick_prompt(sway, backgrounds, bindings)[0]
    return pointers[int(idx_str)]


def discover_and_configure(
    sway: SwayClient,
    *,
    hardware: bool = True,
    state_path: Path = DEFAULT_STATE_PATH,
    images_dir: Path = DEFAULT_IMAGES_DIR,
) -> DiscoveredDisplays:
    """Discover outputs/inputs, configure Sway seats, and cap TV mode.

    Waits until two outputs are connected (displaying ``tv-not-connected.png``
    while waiting), then resolves the touchscreen/TV outputs and visitors'
    keyboard/mouse from ``state_path`` or automatically via EDID physical area
    and ``vendor:product`` input grouping. When either remains ambiguous, runs
    an on-screen Sway binding prompt and writes the selection to ``state_path``.

    Applies ``TOUCH_BG`` to the touchscreen output, isolates ``seat touch``
    (fallback enabled, touchscreen mapped to touch output) from ``seat0``
    (fallback disabled, audience devices attached, pointer mapped to TV,
    ``srvrkeys:none`` blocking host VT switching) when ``hardware=True``,
    consumes QEMU GTK hotkeys on audience keyboards, disables ``seat0``
    shortcut inhibition, and caps TV resolution to ``<= 1920x1200``.
    """
    outputs = _show_waiting_bg_and_wait_for_two_outputs(sway, images_dir)
    inputs = sway.get_inputs()

    saved = load_saved_hardware(state_path, outputs, inputs)
    if saved is not None:
        touch: str | None = saved.touch_output
        tv: str | None = saved.tv_output
        kbd: str | None = saved.keyboard
        mouse: str | None = saved.mouse
    else:
        edid_pair = resolve_outputs_by_edid(outputs)
        touch, tv = edid_pair if edid_pair else (None, None)
        kbd, mouse = None, None

    if hardware:
        classified = classify_inputs(inputs, saved_keyboard=kbd, saved_mouse=mouse)
        touch_devs = classified.touch_devs
        groups = classified.groups
        candidates = classified.candidates
        audience_vps = classified.audience_vps
        audience = classified.audience
        by_id = {d["identifier"]: d for d in inputs}
    else:
        touch_devs = []
        groups = {}
        candidates = []
        audience_vps = set()
        audience = [d for d in inputs if d.get("type") == "keyboard"]
        by_id = {d["identifier"]: d for d in inputs}

    if touch is None or tv is None or audience_vps is None:
        prompt_keyboards = unique_ids(
            audience if audience_vps is not None else candidates,
            "keyboard",
        )
        selection = _keyboard_prompt_step(sway, outputs, prompt_keyboards, images_dir)
        touch = selection.touch_output
        tv = selection.tv_output
        kbd = selection.keyboard_id
        if audience_vps is None:
            mouse = _mouse_prompt_step(
                sway, touch, tv, unique_ids(candidates, "pointer"), images_dir
            )
            audience_vps = {_vp(by_id[kbd]), _vp(by_id[mouse])}
            audience = [d for g in audience_vps for d in groups.get(g, ())]
        elif hardware:
            mouse = pick_representative_mouse(audience, kbd)
        write_saved_hardware(
            state_path, build_saved_hardware(outputs, touch, tv, kbd, mouse)
        )

    assert touch is not None and tv is not None
    sway.command(f"output {sway_quote(touch)} bg {TOUCH_BG}")

    if hardware:
        # Setting fallback on any seat disables Sway's implicit seat0 fallback.
        sway.command("seat touch fallback true")
        sway.command("seat seat0 fallback false")
        for dev_id in unique_ids(touch_devs):
            sway.command(f"seat touch attach {sway_quote(dev_id)}")
            sway.command(
                f"input {sway_quote(dev_id)} map_to_output {sway_quote(touch)}"
            )
        for dev_id in unique_ids(audience):
            sway.command(f"seat seat0 attach {sway_quote(dev_id)}")
        for ptr_id in unique_ids(audience, "pointer"):
            sway.command(f"input {sway_quote(ptr_id)} map_to_output {sway_quote(tv)}")
        for kbd_id in unique_ids(audience, "keyboard"):
            sway.command(f"input {sway_quote(kbd_id)} xkb_options srvrkeys:none")

    for kbd_id in unique_ids(audience, "keyboard"):
        for key in QEMU_HOTKEYS:
            sway.command(
                f"bindsym --input-device={sway_quote(kbd_id)} Ctrl+Alt+{key} nop"
            )
    sway.command("seat seat0 shortcuts_inhibitor disable")

    tv_info = outputs[0] if outputs[0]["name"] == tv else outputs[1]
    target_mode = suggest_new_tv_mode(tv_info)
    if target_mode is not None:
        w, h = target_mode
        sway.command(f"output {sway_quote(tv)} mode {w}x{h}")

    return DiscoveredDisplays(touch_output=touch, tv_output=tv)
