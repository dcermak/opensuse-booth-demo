#!/bin/bash
# Pre-verification spike runner executed inside the verification container.
# Supports two modes:
#   MODE=nested   (WLR_BACKENDS=wayland, WLR_WL_OUTPUTS=2 on a dev desktop)
#   MODE=hardware (WLR_BACKENDS=drm,libinput via host seatd on booth hardware)
set -euo pipefail
umask 077

: "${HOME:=/home/booth}"
: "${XDG_RUNTIME_DIR:=/tmp/booth-runtime}"
: "${TMPDIR:=/var/tmp}"
: "${MODE:=nested}"
: "${USE_GL:=0}"
: "${VM_IMAGE:=/images/test.qcow2}"
: "${VM_RAM_MB:=4096}"
: "${VM_CPUS:=4}"
: "${API_ADDR:=127.0.0.2}"
: "${API_PORT:=8080}"

: "${GLYCIN_DISABLE_SANDBOX:=i-know-the-risks}"

export HOME XDG_RUNTIME_DIR TMPDIR GLYCIN_DISABLE_SANDBOX
export MOZ_ENABLE_WAYLAND=1 GDK_BACKEND=wayland
unset DISPLAY

mkdir -p "$XDG_RUNTIME_DIR" "$HOME/profile"
chmod 0700 "$XDG_RUNTIME_DIR" "$HOME/profile"

PARENT_WAYLAND_DISPLAY=""
case "$MODE" in
    nested)
        export WLR_BACKENDS=wayland WLR_WL_OUTPUTS=2
        PARENT_WAYLAND_DISPLAY="${WAYLAND_DISPLAY:?Set WAYLAND_DISPLAY for nested mode}"
        unset WAYLAND_DISPLAY LIBSEAT_BACKEND SEATD_SOCK
        ;;
    hardware)
        export WLR_BACKENDS=drm,libinput LIBSEAT_BACKEND=seatd SEATD_SOCK=/run/seatd.sock
        unset WAYLAND_DISPLAY
        test -S "$SEATD_SOCK" || { echo "Missing seatd socket: $SEATD_SOCK" >&2; exit 1; }
        ;;
    *)
        echo "Unsupported MODE: $MODE (expected nested or hardware)" >&2
        exit 1
        ;;
esac

test -f "$VM_IMAGE" || { echo "Missing VM image: $VM_IMAGE" >&2; exit 1; }

TEASER_PNG=/etc/booth/teaser.png

cleanup() {
    local rc=$?
    kill "${WATCH_PID:-}" "${FF_PID:-}" "${HTTP_PID:-}" "${SWAY_PID:-}" 2>/dev/null || true
    wait 2>/dev/null || true
    exit "$rc"
}
trap cleanup EXIT INT TERM

# 1. Minimal Sway config (no keybindings, focus rules, seats configured live via swaymsg).
SWAY_CFG="$XDG_RUNTIME_DIR/sway.conf"
cat > "$SWAY_CFG" <<'EOF'
default_border none
default_floating_border none
focus_follows_mouse no
mouse_warping none
output * dpms on
EOF

export SWAYSOCK="$XDG_RUNTIME_DIR/sway-ipc.sock"
if [[ "$MODE" == "nested" ]]; then
    WAYLAND_DISPLAY="$PARENT_WAYLAND_DISPLAY" sway -c "$SWAY_CFG" &
else
    sway -c "$SWAY_CFG" &
fi
SWAY_PID=$!

SWAY_WAYLAND_DISPLAY=""
for _ in $(seq 1 100); do
    if [[ -S "$SWAYSOCK" ]]; then
        for sock in "$XDG_RUNTIME_DIR"/wayland-*; do
            if [[ -S "$sock" ]]; then
                SWAY_WAYLAND_DISPLAY=$(basename "$sock")
                break
            fi
        done
        if [[ -n "$SWAY_WAYLAND_DISPLAY" ]]; then
            break
        fi
    fi
    sleep 0.1
done
test -S "$SWAYSOCK" || { echo "Sway IPC socket did not appear" >&2; exit 1; }
test -n "$SWAY_WAYLAND_DISPLAY" || { echo "Sway Wayland socket did not appear in $XDG_RUNTIME_DIR" >&2; exit 1; }
export WAYLAND_DISPLAY="$SWAY_WAYLAND_DISPLAY"

# 2. Output & input discovery (saved choice, EDID, interactive prompt), seats,
#    QEMU hotkey blocking and TV mode cap.
DISCOVERED=$(booth-discover "$MODE")
read -r TOUCH_OUTPUT TV_OUTPUT <<<"$DISCOVERED"
echo "Outputs: TOUCH=$TOUCH_OUTPUT TV=$TV_OUTPUT"

# Pin workspaces and set the teaser wallpaper.
swaymsg "workspace kiosk output $TOUCH_OUTPUT"
swaymsg "workspace vm output $TV_OUTPUT"
swaymsg "workspace teaser output $TV_OUTPUT"
swaymsg "output $TV_OUTPUT bg $TEASER_PNG fill"
swaymsg 'assign [app_id="^firefox"] workspace kiosk'
swaymsg 'for_window [app_id="^firefox"] fullscreen enable'
swaymsg 'assign [app_id="^qemu"] workspace vm'
swaymsg 'for_window [app_id="^qemu"] fullscreen enable'

# 3. Any output set change ends this run so the caller restarts it.
python3 - <<'PYEOF' &
import json, subprocess

def names():
    out = subprocess.check_output(["swaymsg", "-t", "get_outputs", "-r"])
    return sorted(o["name"] for o in json.loads(out))

initial = names()
sub = subprocess.Popen(["swaymsg", "-t", "subscribe", "-m", "-r", '["output"]'],
                       stdout=subprocess.PIPE, text=True)
for line in sub.stdout:
    if "change" in json.loads(line) and names() != initial:
        break
sub.kill()
PYEOF
WATCH_PID=$!

# 4. Resolve UEFI OVMF firmware and QEMU args before starting HTTP/VM supervisor.
read -r OVMF_CODE OVMF_CODE_FMT OVMF_VARS OVMF_VARS_FMT < <(
python3 - <<'PYEOF'
import fnmatch, glob, json, os, sys
for path in sorted(glob.glob("/usr/share/qemu/firmware/*.json")):
    d = json.load(open(path))
    m = d.get("mapping", {})
    feats = set(d.get("features", []))
    targets = d.get("targets", [])
    if (
        m.get("device") == "flash"
        and m.get("mode", "split") == "split"
        and "executable" in m
        and "nvram-template" in m
        and "requires-smm" not in feats
        and "secure-boot" not in feats
    ):
        if any(
            t.get("architecture") == "x86_64"
            and any(fnmatch.fnmatch("pc-q35-9.0", pat) for pat in t.get("machines", []))
            for t in targets
        ):
            ex, nv = m["executable"], m["nvram-template"]
            if os.path.exists(ex["filename"]) and os.path.exists(nv["filename"]):
                print(ex["filename"], ex["format"], nv["filename"], nv["format"])
                sys.exit(0)
sys.exit("No suitable split non-SMM x86_64 OVMF firmware descriptor found")
PYEOF
)

DISPLAY_OPT="gtk,full-screen=on,show-menubar=off,show-tabs=off"
GPU_DEV="virtio-gpu-pci"
if [[ "$USE_GL" == "1" ]]; then
    DISPLAY_OPT="${DISPLAY_OPT},gl=on"
    GPU_DEV="virtio-vga-gl"
fi

ACCEL_ARGS=(-accel tcg)
CPU_ARGS=(-cpu max)
if [[ -r /dev/kvm && -w /dev/kvm ]]; then
    ACCEL_ARGS=(-accel kvm)
    CPU_ARGS=(-cpu host)
fi

QEMU_CMD=(
    qemu-system-x86_64
    -machine q35
    "${ACCEL_ARGS[@]}"
    "${CPU_ARGS[@]}"
    -smp "$VM_CPUS"
    -m "$VM_RAM_MB"
    -nodefaults -monitor none -serial none -audio none
    -drive "if=pflash,unit=0,format=${OVMF_CODE_FMT},readonly=on,file=${OVMF_CODE}"
    -drive "if=pflash,unit=1,format=${OVMF_VARS_FMT},snapshot=on,file=${OVMF_VARS}"
    -drive "file=${VM_IMAGE},format=qcow2,if=virtio,snapshot=on"
    -device "$GPU_DEV"
    -device virtio-tablet-pci
    -netdev user,id=net0 -device virtio-net-pci,netdev=net0
    -display "$DISPLAY_OPT"
)

# 5. Start loopback HTTP + VM lifecycle server BEFORE Firefox so kiosk loads cleanly.
python3 - "$API_ADDR" "$API_PORT" "${QEMU_CMD[@]}" <<'PYEOF' &
import json
import signal
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HTML = b"""<!doctype html>
<html><head><meta charset="utf-8"><title>Booth Verify Kiosk</title>
<style>
  html, body { margin: 0; height: 100%; background: #173f4f; color: #fff;
    font-family: sans-serif; touch-action: manipulation; user-select: none; }
  .grid { display: grid; grid-template-columns: 1fr 1fr; grid-template-rows: 1fr 1fr; height: 100%; }
  .grid button { font-size: 2rem; border: 2px solid #35b9ab; background: #1e4d60; color: #fff; }
  .grid button.hit { background: #73ba25; color: #173f4f; }
  #controls { position: fixed; top: 50%; left: 50%; transform: translate(-50%, -50%);
    display: flex; flex-direction: column; align-items: center; gap: 0.75rem;
    padding: 1.5rem 2rem; border-radius: 0.75rem; background: rgba(16, 42, 53, 0.94);
    border: 2px solid #73ba25; box-shadow: 0 8px 24px rgba(0, 0, 0, 0.45); }
  #status { font-size: 1.25rem; }
  #launch-btn { font-size: 1.5rem; font-weight: 700; padding: 0.9rem 2rem; border: none;
    border-radius: 0.5rem; background: #73ba25; color: #173f4f; cursor: pointer; }
  #launch-btn:disabled { opacity: 0.6; }
</style></head><body>
<div class="grid">
  <button onclick="this.classList.toggle('hit')">Top-Left</button>
  <button onclick="this.classList.toggle('hit')">Top-Right</button>
  <button onclick="this.classList.toggle('hit')">Bottom-Left</button>
  <button onclick="this.classList.toggle('hit')">Bottom-Right</button>
</div>
<div id="controls">
  <div id="status">Checking VM...</div>
  <button id="launch-btn" onclick="launchVm()">Launch VM</button>
</div>
<script>
  const statusEl = document.getElementById('status');
  const launchBtn = document.getElementById('launch-btn');
  function applyState(active) {
    statusEl.textContent = active ? 'VM running on TV' : 'No VM running (teaser on TV)';
    launchBtn.textContent = active ? 'Restart VM' : 'Launch VM';
  }
  async function refresh() {
    try {
      const res = await fetch('/api/status');
      if (res.ok) applyState((await res.json()).active);
    } catch (_) {}
  }
  async function launchVm() {
    launchBtn.disabled = true;
    statusEl.textContent = 'Launching VM...';
    try {
      const res = await fetch('/api/launch', { method: 'POST' });
      if (res.ok) applyState((await res.json()).active);
    } finally {
      launchBtn.disabled = false;
      refresh();
    }
  }
  refresh();
  setInterval(refresh, 1000);
</script>
</body></html>"""

ADDR, PORT = sys.argv[1], int(sys.argv[2])
QEMU_CMD = sys.argv[3:]

lock = threading.Lock()
active_proc = None
generation = 0


def stop_proc(proc):
    if proc is not None and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def wait_vm(gen, proc):
    global active_proc
    proc.wait()
    with lock:
        if generation == gen:
            active_proc = None
            subprocess.run(
                ["swaymsg", "workspace", "teaser"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )


def launch_vm():
    global active_proc, generation
    if not lock.acquire(blocking=False):
        return False
    try:
        stop_proc(active_proc)
        active_proc = None
        subprocess.run(["swaymsg", "workspace", "vm"], check=True, stdout=subprocess.DEVNULL)
        generation += 1
        gen = generation
        proc = subprocess.Popen(QEMU_CMD)
        active_proc = proc
        threading.Thread(target=wait_vm, args=(gen, proc), daemon=True).start()
        return True
    finally:
        lock.release()


class Handler(BaseHTTPRequestHandler):
    def send_json(self, code, payload):
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/api/status":
            proc = active_proc
            active = proc is not None and proc.poll() is None
            self.send_json(200, {"active": active})
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(HTML)))
        self.end_headers()
        self.wfile.write(HTML)

    def do_POST(self):
        if self.path != "/api/launch":
            self.send_error(404)
            return
        if not launch_vm():
            self.send_json(409, {"error": "busy"})
            return
        self.send_json(200, {"active": True})

    def log_message(self, *_args):
        pass


server = ThreadingHTTPServer((ADDR, PORT), Handler)


def handle_signal(_signum, _frame):
    stop_proc(active_proc)
    sys.exit(0)


signal.signal(signal.SIGTERM, handle_signal)
signal.signal(signal.SIGINT, handle_signal)
server.serve_forever()
PYEOF
HTTP_PID=$!

# Wait until HTTP port is listening.
python3 - "$API_ADDR" "$API_PORT" <<'PYEOF'
import socket, sys, time
addr, port = sys.argv[1], int(sys.argv[2])
for _ in range(50):
    try:
        with socket.create_connection((addr, port), timeout=0.2):
            sys.exit(0)
    except OSError:
        time.sleep(0.1)
sys.exit("HTTP server did not start")
PYEOF

# 6. Prepare Firefox kiosk profile and launch on touch output.
cat > "$HOME/profile/user.js" <<'EOF'
user_pref("apz.allow_zooming", false);
user_pref("network.captive-portal-service.enabled", false);
user_pref("browser.quitShortcut.disabled", true);
user_pref("browser.tabs.closeWindowWithLastTab", false);
user_pref("browser.shell.checkDefaultBrowser", false);
user_pref("browser.aboutwelcome.enabled", false);
user_pref("browser.startup.homepage_override.mstone", "ignore");
EOF

swaymsg "workspace kiosk"
firefox --no-remote --profile "$HOME/profile" --kiosk "http://${API_ADDR}:${API_PORT}/" &
FF_PID=$!

# Wait for Firefox to map before moving seat0 off the kiosk workspace.
FF_MAPPED=0
for _ in $(seq 1 100); do
    if swaymsg -t get_tree -r | jq -e '.. | objects | select(.app_id? | tostring | startswith("firefox"))' >/dev/null; then
        FF_MAPPED=1
        break
    fi
    sleep 0.2
done
(( FF_MAPPED == 1 )) || { echo "Firefox window did not map on Sway" >&2; exit 1; }

# Move seat0 off the kiosk so new-window focus never leaves it typing into Firefox.
swaymsg "workspace teaser"

# 7. Launch initial QEMU session via the API.
python3 - "$API_ADDR" "$API_PORT" <<'PYEOF'
import sys, urllib.request
req = urllib.request.Request(f"http://{sys.argv[1]}:{sys.argv[2]}/api/launch", method="POST", data=b"")
with urllib.request.urlopen(req) as resp:
    if resp.status != 200:
        sys.exit(f"Unexpected launch status: {resp.status}")
PYEOF

sleep 3
echo "=== Sway tree snapshot ==="
swaymsg -t get_tree -r | jq '[.. | objects | select(.app_id? != null) | {app_id, name, focused, rect}]'

while true; do
    DONE=""
    wait -n -p DONE "$WATCH_PID" "$SWAY_PID" "$FF_PID" "$HTTP_PID" || true
    if [[ "$DONE" == "$WATCH_PID" ]]; then
        echo "Output set changed, exiting for restart" >&2
        exit 75
    else
        exit 1
    fi
done
