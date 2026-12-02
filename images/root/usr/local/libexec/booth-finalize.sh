#!/bin/bash
set -uo pipefail

PORT="/dev/virtio-ports/booth.finalize"
MODE="finalize"
if [ -n "${CREDENTIALS_DIRECTORY:-}" ] && [ -r "${CREDENTIALS_DIRECTORY}/booth.finalize_mode" ]; then
    MODE="$(tr -d '[:space:]' < "${CREDENTIALS_DIRECTORY}/booth.finalize_mode")"
fi

echo "booth-finalize: starting (mode=${MODE})"

# Wait for default target (graphical.target on desktops, multi-user.target on MicroOS)
TARGET="$(systemctl get-default 2>/dev/null || echo multi-user.target)"
for _ in $(seq 1 180); do
    if systemctl is-active --quiet "$TARGET"; then
        break
    fi
    sleep 1
done

# Wait for autologin demo session
DEMO_SESSION=""
for _ in $(seq 1 180); do
    DEMO_SESSION="$(loginctl list-sessions --no-legend 2>/dev/null | awk '$3 == "demo" { print $1; exit }')"
    if [ -n "$DEMO_SESSION" ]; then
        break
    fi
    sleep 1
done
echo "booth-finalize: target=${TARGET} session=${DEMO_SESSION:-none}"

# On Kalpa during Pass 1 (finalize), wait for kalpa-firstboot Flathub installation to complete
if [ "$MODE" = "finalize" ] && { [ -x /usr/bin/kalpa-firstboot ] || ls /etc/xdg/autostart/*kalpa-firstboot* >/dev/null 2>&1; }; then
    echo "booth-finalize: Kalpa detected, waiting for kalpa-firstboot"
    for _ in $(seq 1 30); do
        pgrep -f '/usr/bin/kalpa-firstboot' >/dev/null 2>&1 && break
        sleep 1
    done
    while pgrep -f '/usr/bin/kalpa-firstboot' >/dev/null 2>&1; do
        sleep 5
    done
    echo "booth-finalize: kalpa-firstboot finished"
fi

# Give desktop session a few seconds to settle before inspecting / cleaning
sleep 5

FLATPAK_APPS=0
if command -v flatpak >/dev/null 2>&1; then
    FLATPAK_APPS="$(runuser -u demo -- flatpak list --app --columns=application 2>/dev/null | wc -l | tr -d '[:space:]')"
fi

if [ "$MODE" = "finalize" ]; then
    # Remove persisted headless screen geometry so KDE follows the booth TV resolution
    rm -f /home/demo/.config/kwinoutputconfig.json
    # Clear welcome-app "seen" markers created during the finalization login so visitors see them
    rm -rf /home/demo/.config/plasma-welcomerc \
           /home/demo/.config/opensuse-welcome \
           /home/demo/.config/gnome-tour*
    fstrim -av || true
fi

FAILED_UNITS="$(systemctl --failed --no-legend --plain 2>/dev/null | awk '{print $1}' | paste -sd, -)"
LOCALE_VAL="$(grep -m1 '^LANG=' /etc/locale.conf 2>/dev/null | cut -d= -f2- | tr -d '"' || true)"
KEYMAP_VAL="$(grep -m1 '^KEYMAP=' /etc/vconsole.conf 2>/dev/null | cut -d= -f2- | tr -d '"' || true)"
UPTIME_SEC="$(awk '{printf "%.1f", $1}' /proc/uptime)"

OK="true"
if [ -z "$DEMO_SESSION" ]; then
    OK="false"
fi
if [ "$MODE" = "smoke" ] && [ -n "$FAILED_UNITS" ]; then
    OK="false"
fi

if [ -w "$PORT" ]; then
    python3 - "$MODE" "$OK" "$TARGET" "$DEMO_SESSION" "$FAILED_UNITS" "$LOCALE_VAL" "$KEYMAP_VAL" "$FLATPAK_APPS" "$UPTIME_SEC" > "$PORT" <<'PY'
import json, sys
mode, ok, target, session, failed, locale, keymap, flatpaks, uptime = sys.argv[1:10]
print(json.dumps({
    "mode": mode,
    "ok": ok == "true",
    "target": target,
    "session": session or None,
    "failed_units": [u for u in failed.split(",") if u],
    "locale": locale or None,
    "keymap": keymap or None,
    "flatpak_apps": int(flatpaks or 0),
    "uptime_sec": float(uptime),
}))
PY
fi

sleep 2
systemctl poweroff
