#!/usr/bin/python3
"""Output and input discovery (design/display-and-input.md).

Usage: booth-discover nested|hardware
Prints "<touch_output> <tv_output>" on stdout.
"""

from collections import Counter
import glob
import json
import os
import re
import subprocess
import sys
import time

STATE = "/var/lib/booth/state/hardware.json"
IMAGES = "/usr/share/booth"
QEMU_HOTKEYS = ("f", "m", "g", "q", "plus", "equal", "minus", "0")
MAX_W, MAX_H = 1920, 1200
SOLID = "'#173f4f' solid_color"


def sway(cmd):
    print("swaymsg:", cmd, file=sys.stderr)
    subprocess.run(["swaymsg", cmd], check=True, stdout=subprocess.DEVNULL)


def query(kind):
    return json.loads(subprocess.check_output(["swaymsg", "-t", kind, "-r"]))


def wait_for_two_outputs():
    sway(f"output * bg {IMAGES}/tv-not-connected.png fill")
    while len(outputs := query("get_outputs")) != 2:
        time.sleep(0.5)
    return sorted(outputs, key=lambda o: o["name"])


def mms(o):
    return (o.get("make"), o.get("model"), o.get("serial"))


def matches(entry, output, outputs):
    if sum(mms(o) == mms(output) for o in outputs) > 1:
        return entry.get("name") == output["name"]
    return mms(entry) == mms(output)


def load_saved(outputs, inputs):
    try:
        with open(STATE) as f:
            saved = json.load(f)
    except FileNotFoundError:
        return None
    names = []
    for role in ("touch_output", "tv_output"):
        hits = [o["name"] for o in outputs if matches(saved[role], o, outputs)]
        if len(hits) != 1:
            return None
        names.append(hits[0])
    ids = {i["identifier"] for i in inputs}
    if names[0] == names[1] or any(
        saved.get(k) and saved[k] not in ids for k in ("keyboard", "mouse")
    ):
        return None
    return names[0], names[1], saved.get("keyboard"), saved.get("mouse")


def save(outputs, touch, tv, kbd, mouse):
    by_name = {o["name"]: o for o in outputs}
    entry = lambda name: dict(
        zip(("make", "model", "serial"), mms(by_name[name])), name=name
    )
    data = {"touch_output": entry(touch), "tv_output": entry(tv)}
    data.update({k: v for k, v in (("keyboard", kbd), ("mouse", mouse)) if v})
    with open(STATE + ".tmp", "w") as f:
        json.dump(data, f, indent=2)
    os.replace(STATE + ".tmp", STATE)


def edid_area(name):
    for path in glob.glob(f"/sys/class/drm/card*-{name}/edid"):
        with open(path, "rb") as f:
            data = f.read()
        if len(data) >= 23 and data[21] and data[22]:
            return data[21] * data[22]
    return 0


def outputs_by_edid(outputs):
    areas = sorted((edid_area(o["name"]), o["name"]) for o in outputs)
    if areas[0][0] == 0 or areas[0][0] == areas[1][0]:
        return None
    return areas[0][1], areas[1][1]


def vp(i):
    return (i.get("vendor", 0), i.get("product", 0))


def pick(backgrounds, bindings):
    """Show the prompt backgrounds and return the arguments of the first matching pick."""
    expected = {"nop " + spec.split(" nop ")[1] for spec in bindings}
    for name, bg in backgrounds.items():
        sway(f"output {name} bg {bg}")
    sub = subprocess.Popen(
        ["swaymsg", "-t", "subscribe", "-m", "-r", '["binding"]'],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        for spec in bindings:
            sway(f"bindsym {spec}")
        for line in sub.stdout:
            command = json.loads(line).get("binding", {}).get("command", "")
            if command in expected:
                return command.split()[2:]
        sys.exit("Sway binding subscription ended")
    finally:
        sub.kill()
        for spec in bindings:
            sway(f"unbindsym {spec.split(' nop ')[0]}")


def keyboard_step(outputs, keyboards):
    if not keyboards:
        sys.exit("No keyboard available to answer the prompt")
    backgrounds = {
        o["name"]: f"{IMAGES}/prompt-{n}.png fill" for n, o in enumerate(outputs, 1)
    }
    bindings = [
        f"--input-device={k} {key} nop pick {k} {n}"
        for k in keyboards
        for n in (1, 2)
        for key in (str(n), f"KP_{n}")
    ]
    kbd, n = pick(backgrounds, bindings)
    touch = outputs[int(n) - 1]["name"]
    tv = outputs[2 - int(n)]["name"]
    return touch, tv, kbd


def mouse_step(touch, tv, pointers):
    if not pointers:
        sys.exit("No pointer available to answer the prompt")
    backgrounds = {touch: SOLID, tv: f"{IMAGES}/prompt-mouse.png fill"}
    bindings = [
        f"--whole-window --input-device={p} button1 nop pick {p}" for p in pointers
    ]
    return pick(backgrounds, bindings)[0]


def cap_tv_mode(output):
    cur = output.get("current_mode") or {}
    nw, nh = cur.get("width"), cur.get("height")
    fits = [
        m
        for m in output.get("modes", [])
        if m["width"] <= MAX_W and m["height"] <= MAX_H
    ]
    if not nw or not fits:
        return
    same_aspect = [m for m in fits if m["width"] * nh == m["height"] * nw]
    best = max(same_aspect or fits, key=lambda m: m["width"] * m["height"])
    if (best["width"], best["height"]) != (nw, nh):
        sway(f"output {output['name']} mode {best['width']}x{best['height']}")


def ids(devices, kind):
    return list(dict.fromkeys(i["identifier"] for i in devices if i["type"] == kind))


def sysfs_physical_devices():
    # TODO docstring, return type
    devs = {}
    for path in glob.glob("/sys/class/input/input*"):
        try:
            with open(f"{path}/id/vendor") as f:
                vendor = int(f.read().strip(), 16)
            with open(f"{path}/id/product") as f:
                product = int(f.read().strip(), 16)
            with open(f"{path}/name") as f:
                name = f.read().strip()
            with open(f"{path}/phys") as f:
                phys = f.read().strip()
            with open(f"{path}/uniq") as f:
                uniq = f.read().strip()
        except OSError:
            continue
        phys_base = re.sub(r"/input\d+", "", phys)
        devs.setdefault((vendor, product, name), set()).add((phys_base, uniq))
    return devs


def main():
    hardware = sys.argv[1] == "hardware"
    outputs = wait_for_two_outputs()
    inputs = query("get_inputs")

    saved = load_saved(outputs, inputs)
    touch, tv, kbd, mouse = saved or (
        (outputs_by_edid(outputs) or (None, None)) + (None, None)
    )

    if hardware:
        touch_vps = {vp(i) for i in inputs if i["type"] == "touch"}
        touch_devs = [
            i
            for i in inputs
            if i["type"] == "touch" or (vp(i) in touch_vps and vp(i)[0] != 0)
        ]
        groups = {}
        for i in inputs:
            if vp(i)[0] != 0 and vp(i) not in touch_vps:
                groups.setdefault(vp(i), []).append(i)
        candidates = [i for g in groups.values() for i in g]
        kbd_counts = Counter(
            i["identifier"] for i in candidates if i["type"] == "keyboard"
        )
        if any(c > 1 for c in kbd_counts.values()):
            phys_devs = sysfs_physical_devices()
            for i in candidates:
                if i["type"] == "keyboard" and kbd_counts[i["identifier"]] > 1:
                    key = (i.get("vendor", 0), i.get("product", 0), i.get("name", ""))
                    if len(phys_devs.get(key, ())) > 1:
                        sys.exit(
                            "Identical keyboard identifiers found: admin keyboards must be a "
                            "different model than the audience keyboard and plugged in after boot"
                        )
        kbd_groups = {
            g
            for g, devs in groups.items()
            if any(d["type"] == "keyboard" for d in devs)
        }
        has_kbd = bool(ids(candidates, "keyboard"))
        has_ptr = bool(ids(candidates, "pointer"))
        by_id = {i["identifier"]: i for i in inputs}
        if kbd and mouse:
            audience_vps = {vp(by_id[kbd]), vp(by_id[mouse])}
        elif has_kbd and has_ptr and (
            len(groups) == 1 or (len(groups) == 2 and len(kbd_groups) == 1)
        ):
            audience_vps = set(groups)
        elif has_kbd and has_ptr:
            audience_vps = None
        else:
            sys.exit("Audience keyboard and mouse not found")
        audience = [i for g in (audience_vps or ()) for i in groups.get(g, [])]
    else:
        touch_devs, candidates, audience_vps = [], [], set()
        audience = [i for i in inputs if i["type"] == "keyboard"]

    prompted = touch is None or audience_vps is None
    if prompted:
        keyboards = ids(
            audience if audience_vps is not None else candidates, "keyboard"
        )
        touch, tv, kbd = keyboard_step(outputs, keyboards)
        if audience_vps is None:
            mouse = mouse_step(touch, tv, ids(candidates, "pointer"))
            audience_vps = {vp(by_id[kbd]), vp(by_id[mouse])}
            audience = [i for g in audience_vps for i in groups.get(g, [])]
        elif hardware:
            mouse = next(iter(ids(audience, "pointer")), None)
        save(outputs, touch, tv, kbd, mouse)

    sway(f"output {touch} bg {SOLID}")

    if hardware:
        # Setting fallback on any seat disables Sway's implicit seat0 fallback.
        sway("seat touch fallback true")
        sway("seat seat0 fallback false")
        for i in touch_devs:
            sway(f"seat touch attach '{i['identifier']}'")
            sway(f"input '{i['identifier']}' map_to_output {touch}")
        for i in audience:
            sway(f"seat seat0 attach '{i['identifier']}'")
        for p in ids(audience, "pointer"):
            sway(f"input '{p}' map_to_output {tv}")
        for k in ids(audience, "keyboard"):
            sway(f"input '{k}' xkb_options srvrkeys:none")

    for k in ids(audience, "keyboard"):
        for key in QEMU_HOTKEYS:
            sway(f"bindsym --input-device={k} Ctrl+Alt+{key} nop")
    sway("seat seat0 shortcuts_inhibitor disable")

    cap_tv_mode(next(o for o in outputs if o["name"] == tv))
    print(touch, tv)


if __name__ == "__main__":
    main()
