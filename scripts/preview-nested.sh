#!/bin/bash
# Run the production booth container nested inside your current Wayland desktop
# with 2 outputs (WL-1 = touchscreen kiosk, WL-2 = TV / QEMU).
set -euo pipefail

usage() {
    cat >&2 <<'EOF'
Usage: scripts/preview-nested.sh [--no-build] [--gl] [IMAGES_DIR]

Launches the production opensuse-booth container nested in Wayland using the
built-in config and .qcow2 images from IMAGES_DIR (default: build/images).
EOF
    exit 2
}

NO_BUILD=0
USE_GL=false
while (( $# > 0 )); do
    case "$1" in
        --no-build) NO_BUILD=1; shift ;;
        --gl) USE_GL=true; shift ;;
        -h|--help) usage ;;
        -*) usage ;;
        *) break ;;
    esac
done
(( $# <= 1 )) || usage

ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
IMAGES_DIR=$(realpath -e -- "${1:-$ROOT/build/images}")
test -d "$IMAGES_DIR" || { echo "Expected an images directory: $IMAGES_DIR" >&2; exit 2; }
CONTAINER_IMAGE="${BOOTH_IMAGE:-localhost/opensuse-booth:latest}"

: "${WAYLAND_DISPLAY:?Run this from a Wayland desktop session}"
SOCKET="$WAYLAND_DISPLAY"
if [[ "$SOCKET" != /* ]]; then
    : "${XDG_RUNTIME_DIR:?Set XDG_RUNTIME_DIR for the desktop session}"
    SOCKET="$XDG_RUNTIME_DIR/$SOCKET"
fi
test -S "$SOCKET" || { echo "Missing desktop Wayland socket: $SOCKET" >&2; exit 1; }

if (( NO_BUILD == 0 )); then
    podman build -f "$ROOT/Containerfile" -t "$CONTAINER_IMAGE" "$ROOT"
fi

TMP_DIR=$(mktemp -d)
trap 'rm -rf -- "$TMP_DIR"' EXIT
mkdir -p "$TMP_DIR/state"

cat > "$TMP_DIR/state/hardware.json" <<'EOF'
{"touch_output": {"name": "WL-1"}, "tv_output": {"name": "WL-2"}}
EOF

ETC_ARGS=()
if [[ "$USE_GL" == "true" ]]; then
    mkdir -p "$TMP_DIR/etc"
    cp -a "$ROOT/assets/teaser.png" "$TMP_DIR/etc/teaser.png"
    cp -a "$ROOT/config/icons" "$TMP_DIR/etc/icons"
    cp -a "$ROOT/config/screenshots" "$TMP_DIR/etc/screenshots"
    sed "s|gl = false|gl = true|" "$ROOT/config/distros.toml" > "$TMP_DIR/etc/distros.toml"
    ETC_ARGS=(--volume "$TMP_DIR/etc:/etc/booth:ro")
fi

KVM_ARGS=()
[[ -e /dev/kvm ]] && KVM_ARGS=(--device /dev/kvm)
DRI_ARGS=()
[[ "$USE_GL" == "true" && -d /dev/dri ]] && DRI_ARGS=(--device /dev/dri)

podman run --rm --init --name booth-preview \
    --userns=keep-id:uid=1000,gid=1000 --user=1000:1000 \
    --cap-drop=all --cap-add=SYS_CHROOT \
    --shm-size=512m --security-opt label=disable \
    "${KVM_ARGS[@]}" "${DRI_ARGS[@]}" \
    "${ETC_ARGS[@]}" \
    --volume "$SOCKET:/run/host-wayland.sock:ro" \
    --volume "$IMAGES_DIR:/var/lib/booth/images:ro" \
    --volume "$TMP_DIR/state:/var/lib/booth/state:rw" \
    --env WAYLAND_DISPLAY=/run/host-wayland.sock \
    "$CONTAINER_IMAGE" \
    --mode nested
