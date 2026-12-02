#!/bin/bash
# Check 1 (laptop / Wayland desktop): verify 2-output nested Sway + Firefox + QEMU GTK.
set -euo pipefail

usage() {
    cat >&2 <<'EOF'
Usage: scripts/verify/verify-nested.sh [--no-build] [--gl] IMAGE.qcow2

Runs Check 1 inside your current Wayland desktop session using WLR_WL_OUTPUTS=2:
  - WL-1 (simulated touchscreen): Firefox kiosk with 4-corner tap test
  - WL-2 (simulated TV): QEMU GTK fullscreen, ended after 15s idle

The output assignment is pre-filled in a temporary hardware.json.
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

: "${WAYLAND_DISPLAY:?Run this from a Wayland desktop session}"
SOCKET="$WAYLAND_DISPLAY"
if [[ "$SOCKET" != /* ]]; then
    : "${XDG_RUNTIME_DIR:?Set XDG_RUNTIME_DIR for the desktop session}"
    SOCKET="$XDG_RUNTIME_DIR/$SOCKET"
fi
test -S "$SOCKET" || { echo "Missing desktop Wayland socket: $SOCKET" >&2; exit 1; }

if (( NO_BUILD == 0 )); then
    podman build -f "$ROOT/scripts/verify/Containerfile" -t "$CONTAINER_IMAGE" "$ROOT"
fi

KVM_ARGS=()
if [[ -e /dev/kvm ]]; then
    KVM_ARGS=(--device /dev/kvm)
fi
DRI_ARGS=()
if (( USE_GL == 1 )) && [[ -d /dev/dri ]]; then
    DRI_ARGS=(--device /dev/dri)
fi

STATE_DIR=$(mktemp -d)
trap 'rm -rf -- "$STATE_DIR"' EXIT
cat > "$STATE_DIR/hardware.json" <<'EOF'
{"touch_output": {"name": "WL-1"}, "tv_output": {"name": "WL-2"}}
EOF

podman run --rm --init --name booth-verify \
    --userns=keep-id:uid=1000,gid=1000 --user=1000:1000 \
    --cap-drop=all --cap-add=SYS_CHROOT \
    --shm-size=512m --security-opt label=disable \
    "${KVM_ARGS[@]}" "${DRI_ARGS[@]}" \
    --volume "$SOCKET:/run/host-wayland.sock:ro" \
    --volume "$IMAGE_PATH:/images/test.qcow2:ro" \
    --volume "$STATE_DIR:/var/lib/booth/state" \
    --env WAYLAND_DISPLAY=/run/host-wayland.sock \
    --env MODE=nested \
    --env USE_GL="$USE_GL" \
    --env IDLE_TIMEOUT="${IDLE_TIMEOUT:-15}" \
    "$CONTAINER_IMAGE"
