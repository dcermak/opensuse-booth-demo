#!/bin/bash
# Check 2 (real booth hardware with seatd-systemd): verify 2-seat Sway, 2 keyboards,
# touchscreen mapping, interactive prompt, idle session end, and TV power-cycle restarts.
set -euo pipefail

usage() {
    cat >&2 <<'EOF'
Usage: scripts/verify/verify-hardware.sh [--no-build] [--gl] IMAGE.qcow2

Optional env overrides:
  IDLE_TIMEOUT=<sec>       default: 15
  STATE_DIR=<dir>          default: /var/lib/booth/state (delete hardware.json
                           there to get the interactive prompt again)
EOF
    exit 2
}

NO_BUILD=0
USE_GL=0
while (( $# > 0 )); do
    case "$1" in
        --no-build) NO_BUILD=1; shift ;;
        --gl) USE_GL=1; shift ;;
        -h|--help) usage ;;
        -*) usage ;;
        *) break ;;
    esac
done
(( $# == 1 )) || usage

IMAGE_PATH=$(realpath -e -- "$1")
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)
CONTAINER_IMAGE="localhost/opensuse-booth-verify:latest"

test -S /run/seatd.sock || { echo "Missing /run/seatd.sock (start seatd.service first)" >&2; exit 1; }

SEAT_GID=$(getent group seat | cut -d: -f3)
RENDER_GID=$(getent group render | cut -d: -f3)
KVM_GID=$(getent group kvm | cut -d: -f3)
STATE_DIR=${STATE_DIR:-/var/lib/booth/state}
install -d -o 1000 -g 1000 -- "$STATE_DIR"

if (( NO_BUILD == 0 )); then
    podman build -f "$ROOT/scripts/verify/Containerfile" -t "$CONTAINER_IMAGE" "$ROOT"
fi

cat <<'EOF'
=== Booth Hardware Verification Checklist ===
0. Without a saved hardware.json and with ambiguous EDID or input devices: press the number
   shown on the touchscreen on the audience keyboard, then click the audience mouse.
1. Audience keyboard (seat0): types into VM without clicking; Ctrl+Alt+F2 does NOT switch host VT;
   Ctrl+Alt+F/M/G/Q/=/+/-/0 do nothing.
2. Admin keyboard (plugged in / fallback seat touch): Ctrl+Alt+F2 opens tty2; Ctrl+Alt+F1 returns cleanly.
3. Touchscreen: tapping all 4 corners toggles only the 4 Firefox buttons, never moves big-screen cursor.
4. Audience mouse: clamped to big screen; cannot cross onto touchscreen.
5. Idle timeout: after IDLE_TIMEOUT without audience input the VM is closed and the big screen
   shows the teaser; the touchscreen stays on Firefox (touch input does not prevent this).
6. TV power-cycle: the touchscreen shows "TV not connected" until the TV is back, then the
   session restarts without any prompt.
7. In another SSH shell, run: scripts/verify/capture-fixtures.sh
EOF

# Mirrors the Quadlet's Restart=always/RestartSec=3 for output set changes (exit 75).
while true; do
    chvt 1 || true
    rc=0
    podman run --rm --init --name booth-verify \
        --network=host \
        --user=1000:1000 \
        --group-add "$SEAT_GID" --group-add "$RENDER_GID" --group-add "$KVM_GID" \
        --cap-drop=all --cap-add=SYS_CHROOT \
        --shm-size=512m --security-opt label=disable \
        --device /dev/dri --device /dev/kvm \
        --volume /dev/input:/dev/input:ro \
        --volume /run/udev:/run/udev:ro \
        --volume /sys/class/drm:/sys/class/drm:ro \
        --volume /run/seatd.sock:/run/seatd.sock \
        --volume "$IMAGE_PATH:/images/test.qcow2:ro" \
        --volume "$STATE_DIR:/var/lib/booth/state" \
        --env MODE=hardware \
        --env USE_GL="$USE_GL" \
        --env IDLE_TIMEOUT="${IDLE_TIMEOUT:-15}" \
        "$CONTAINER_IMAGE" || rc=$?
    (( rc == 75 )) || exit "$rc"
    sleep 3
done
