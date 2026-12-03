#!/bin/bash
set -euxo pipefail

test -f /.kconfig && . /.kconfig
test -f /.profile && . /.profile

echo "Configure booth image: [${kiwi_iname:-booth}]-[${kiwi_profiles:-}]..."

# Reset machine-specific state so first boot initializes cleanly
rm -f /var/lib/zypp/AnonymousUniqueId \
      /var/lib/systemd/random-seed

# systemd generates fresh machine id, but firstboot is not triggered
echo "" > /etc/machine-id

# Product symlink, build keys, CA certs
for key in /usr/lib/rpm/gnupg/keys/gpg-pubkey*.asc; do
    [ -e "$key" ] && rpm --import "$key" || true
done
update-ca-certificates

# Default console font & XKB layout (overridden at boot by booth-locale.service when credentials are passed)
grep -q '^FONT=' /etc/vconsole.conf 2>/dev/null || echo 'FONT=eurlatgr.psfu' >> /etc/vconsole.conf
install -d -m 0755 /etc/X11/xorg.conf.d
cat > /etc/X11/xorg.conf.d/00-keyboard.conf <<'EOF'
Section "InputClass"
    Identifier "system-keyboard"
    MatchIsKeyboard "on"
    Option "XkbLayout" "us"
EndSection
EOF

# SELinux enforcing + relabel handling (mirrors upstream opensuse-oem & Leap_immutable)
if [ -e /etc/selinux/config ]; then
    sed -i -e 's|^SELINUX=.*|SELINUX=enforcing|g' \
           -e 's|^SELINUXTYPE=.*|SELINUXTYPE=targeted|g' \
           /etc/selinux/config
    if [ "${kiwi_btrfs_root_is_readonly_snapshot:-false}" = "true" ] && [ -f /.autorelabel ]; then
        mv /.autorelabel /etc/selinux/.autorelabel
    fi
fi

# KIWI post-fstab hook: ro=vfs for RO roots + relabel files created late in /etc (boo#1210604, boo#1202000)
cat > /etc/fstab.script <<'EOF'
#!/bin/sh
set -eux
if grep -qE '[[:space:]]/[[:space:]]+btrfs[[:space:]]+.*\bro\b' /etc/fstab; then
    gawk -i inplace '$2 == "/" { sub(/\bro\b/, "ro=vfs", $4); } { print $0 }' /etc/fstab
fi
if [ -e /etc/selinux/config ] && command -v setfiles >/dev/null 2>&1; then
    . /etc/selinux/config
    touch /etc/sysconfig/bootloader
    setfiles -e /proc -e /sys -e /dev "/etc/selinux/${SELINUXTYPE}/contexts/files/file_contexts" /etc || true
fi
EOF
chmod 0755 /etc/fstab.script

# Snapper root config (cannot run snapper create-config inside chroot)
if [ -x /usr/bin/snapper ] && [ -f /usr/share/snapper/config-templates/default ]; then
    mkdir -p /etc/snapper/configs
    cp /usr/share/snapper/config-templates/default /etc/snapper/configs/root
    sed -i 's/^TIMELINE_CREATE=.*$/TIMELINE_CREATE="no"/' /etc/snapper/configs/root
    sed -i 's/^NUMBER_LIMIT=.*$/NUMBER_LIMIT="2-10"/' /etc/snapper/configs/root
    sed -i 's/^NUMBER_LIMIT_IMPORTANT=.*$/NUMBER_LIMIT_IMPORTANT="4-10"/' /etc/snapper/configs/root
    baseUpdateSysConfig /etc/sysconfig/snapper SNAPPER_CONFIGS root
fi

# Demo user privileges (created via install so ownership/modes do not depend on Git)
install -d -o root -g root -m 0750 /etc/sudoers.d
install -o root -g root -m 0440 /dev/stdin /etc/sudoers.d/demo <<'EOF'
demo ALL=(ALL) NOPASSWD: ALL
EOF

# Allow demo to authorize PackageKit / Discover / Flatpak system actions without root password
install -d -o root -g root -m 0755 /etc/polkit-1/rules.d
install -o root -g root -m 0644 /dev/stdin /etc/polkit-1/rules.d/90-booth-demo.rules <<'EOF'
polkit.addRule(function(action, subject) {
    if (subject.user === "demo") {
        return polkit.Result.YES;
    }
});
EOF

chmod 0755 /usr/local/libexec/booth-finalize.sh /usr/local/libexec/booth-locale.sh

# Base services
systemctl enable NetworkManager.service
[ -f /usr/lib/systemd/system/chronyd.service ] && systemctl enable chronyd.service
systemctl enable booth-locale.service

# Helper: enable DM unit when present, replacing display-manager-legacy.service
# (preset-enabled by xdm with Alias=display-manager.service)
enable_display_manager() {
    local unit="$1"
    systemctl disable display-manager-legacy.service 2>/dev/null || true
    if [ -e "/usr/lib/systemd/system/$unit" ] || [ -e "/etc/systemd/system/$unit" ]; then
        systemctl enable --force "$unit"
    fi
}

# Desktop vs TTY autologin + DE-specific baseline (branch on installed packages, not $kiwi_profiles)
if rpm -q gdm >/dev/null 2>&1; then
    systemctl set-default graphical.target
    enable_display_manager gdm.service
    if [ -f /etc/sysconfig/displaymanager ]; then
        baseUpdateSysConfig /etc/sysconfig/displaymanager DISPLAYMANAGER gdm
        baseUpdateSysConfig /etc/sysconfig/displaymanager DISPLAYMANAGER_AUTOLOGIN demo
    fi
    if [ -x /usr/bin/dconf ]; then
        dconf update
    fi
    # Disable GNOME file indexers so they do not bloat the ephemeral overlay
    mkdir -p /etc/systemd/user
    for u in localsearch-3.service tracker-miner-fs-3.service tracker-extract-3.service; do
        ln -sf /dev/null "/etc/systemd/user/$u"
    done
elif rpm -q sddm-qt6 >/dev/null 2>&1 || rpm -q sddm >/dev/null 2>&1; then
    systemctl set-default graphical.target
    enable_display_manager sddm.service
    if [ -f /etc/sysconfig/displaymanager ]; then
        baseUpdateSysConfig /etc/sysconfig/displaymanager DISPLAYMANAGER sddm
        baseUpdateSysConfig /etc/sysconfig/displaymanager DISPLAYMANAGER_AUTOLOGIN demo
    fi
    # Kalpa omits sddm-qt6-branding-openSUSE (10-plasma.conf), leaving 00-general.conf pointing at nonexistent xsessions/default.desktop
    if [ -f /usr/share/wayland-sessions/plasmawayland.desktop ] && ! [ -f /usr/lib/sddm/sddm.conf.d/10-plasma.conf ]; then
        install -d -m 0755 /etc/sddm.conf.d
        cat > /etc/sddm.conf.d/30-booth-session.conf <<'EOF'
[General]
DefaultSession=/usr/share/wayland-sessions/plasmawayland.desktop
EOF
    fi
    # Mask PowerDevil user unit so Plasma never dims/blanks/suspends the VM display
    mkdir -p /etc/systemd/user
    ln -sf /dev/null /etc/systemd/user/plasma-powerdevil.service
elif rpm -q lightdm >/dev/null 2>&1; then
    systemctl set-default graphical.target
    enable_display_manager lightdm.service
    if [ -f /etc/sysconfig/displaymanager ]; then
        baseUpdateSysConfig /etc/sysconfig/displaymanager DISPLAYMANAGER lightdm
        baseUpdateSysConfig /etc/sysconfig/displaymanager DISPLAYMANAGER_AUTOLOGIN demo
    fi
    # Disable whichever XFCE screensaver/locker autostart is actually installed
    for desktop_file in /etc/xdg/autostart/xfce4-screensaver.desktop /etc/xdg/autostart/light-locker.desktop; do
        if [ -f "$desktop_file" ]; then
            grep -q '^Hidden=' "$desktop_file" || echo 'Hidden=true' >> "$desktop_file"
        fi
    done
else
    # MicroOS TTY-only
    systemctl set-default multi-user.target
    install -d -m 0755 /etc/systemd/system/getty@tty1.service.d
    cat > /etc/systemd/system/getty@tty1.service.d/autologin.conf <<'EOF'
[Service]
ExecStart=
ExecStart=-/sbin/agetty -o '-p -f -- \\u' --noclear --autologin demo %I $TERM
EOF
fi

# Pre-build desktop/MIME caches once so update-desktop-database.service can stay masked
if [ -x /usr/bin/update-desktop-database ]; then
    /usr/bin/update-desktop-database --quiet /usr/share/applications || true
fi
if [ -x /usr/bin/suse-update-mime-defaults ]; then
    /usr/bin/suse-update-mime-defaults || true
fi

# Prevent guest suspend/hibernate, scheduled reboots, interactive firstboot prompts, and offline PackageKit updates
for unit in sleep.target suspend.target hibernate.target hybrid-sleep.target \
            rebootmgr.service systemd-firstboot.service packagekit-offline-update.service; do
    ln -sf /dev/null "/etc/systemd/system/$unit"
done

# Mask per-boot cache rebuilders and bare-metal / unused daemons to speed up ephemeral cold boots
for unit in appstream-sync-cache.service update-desktop-database.service \
            NetworkManager-wait-online.service firewalld.service \
            ModemManager.service bluetooth.service \
            cups.service cups.path cups.socket \
            avahi-daemon.service avahi-daemon.socket \
            auditd.service audit-rules.service \
            lvm2-monitor.service lvm2-lvmpolld.socket blk-availability.service \
            mcelog.service smartd.service smartd_generate_opts.path \
            irqbalance.service switcheroo-control.service; do
    ln -sf /dev/null "/etc/systemd/system/$unit"
done

# Mask all system .timer units so stale Persistent=true timers never fire at booth runtime
for timer in /usr/lib/systemd/system/*.timer; do
    [ -e "$timer" ] || continue
    ln -sf /dev/null "/etc/systemd/system/$(basename "$timer")"
done

exit 0
