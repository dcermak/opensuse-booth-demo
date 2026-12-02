#!/bin/bash
# Capture live Sway inputs, outputs, tree, and DRM EDID dimensions from a running
# booth-verify container for use as real integration-test fixtures.
set -euo pipefail

ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)
OUT_DIR="$ROOT/scripts/verify/fixtures"
mkdir -p "$OUT_DIR"

CONTAINER="${CONTAINER_NAME:-booth-verify}"
SWAYSOCK_IN_CONTAINER="/tmp/booth-runtime/sway-ipc.sock"

podman exec -e SWAYSOCK="$SWAYSOCK_IN_CONTAINER" "$CONTAINER" \
    swaymsg -t get_inputs -r > "$OUT_DIR/inputs.json"
podman exec -e SWAYSOCK="$SWAYSOCK_IN_CONTAINER" "$CONTAINER" \
    swaymsg -t get_outputs -r > "$OUT_DIR/outputs.json"
podman exec -e SWAYSOCK="$SWAYSOCK_IN_CONTAINER" "$CONTAINER" \
    swaymsg -t get_tree -r > "$OUT_DIR/tree.json"

python3 - > "$OUT_DIR/edid.txt" <<'PYEOF'
import glob
for path in sorted(glob.glob("/sys/class/drm/card*-*/edid")):
    try:
        data = open(path, "rb").read()
    except OSError:
        continue
    if len(data) >= 23:
        print(f"{path}: {data[21]}cm x {data[22]}cm (bytes={len(data)})")
    else:
        print(f"{path}: empty ({len(data)} bytes)")
PYEOF

echo "Captured fixtures in $OUT_DIR:"
ls -la "$OUT_DIR"
