#!/bin/bash
set -euo pipefail

CRED_DIR="${CREDENTIALS_DIRECTORY:-}"
[ -n "$CRED_DIR" ] || exit 0

LOCALE=""
KEYMAP=""
[ -r "$CRED_DIR/booth.locale" ] && LOCALE="$(tr -d '[:space:]' < "$CRED_DIR/booth.locale")"
[ -r "$CRED_DIR/booth.keymap" ] && KEYMAP="$(tr -d '[:space:]' < "$CRED_DIR/booth.keymap")"

[ -n "$LOCALE" ] || [ -n "$KEYMAP" ] || exit 0

if [ -n "$LOCALE" ]; then
    printf 'LANG=%s\n' "$LOCALE" > /etc/locale.conf
fi

if [ -n "$KEYMAP" ]; then
    if [ -f /etc/vconsole.conf ] && grep -q '^KEYMAP=' /etc/vconsole.conf; then
        sed -i "s/^KEYMAP=.*/KEYMAP=${KEYMAP}/" /etc/vconsole.conf
    else
        printf 'KEYMAP=%s\n' "$KEYMAP" >> /etc/vconsole.conf
    fi

    mkdir -p /etc/X11/xorg.conf.d
    cat > /etc/X11/xorg.conf.d/00-keyboard.conf <<EOF
Section "InputClass"
    Identifier "system-keyboard"
    MatchIsKeyboard "on"
    Option "XkbLayout" "${KEYMAP}"
EndSection
EOF

    # KDE / Kalpa Wayland reads kxkbrc
    mkdir -p /etc/xdg
    cat > /etc/xdg/kxkbrc <<EOF
[Layout]
LayoutList=${KEYMAP}
Use=true
EOF

    # GNOME reads input-sources from dconf
    if [ -x /usr/bin/dconf ] && [ -d /etc/dconf/db/booth.d ]; then
        cat > /etc/dconf/db/booth.d/10-booth-keymap <<EOF
[org/gnome/desktop/input-sources]
sources=[('xkb', '${KEYMAP}')]
EOF
        dconf update
    fi
fi
