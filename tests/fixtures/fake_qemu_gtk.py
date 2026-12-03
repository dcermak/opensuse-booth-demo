#!/usr/bin/env python3
"""Minimal GTK3 Wayland window with app_id='qemu-fixture' for headless Sway tests.

Uses libgtk-3.so.0 (installed by qemu-ui-gtk) via ctypes so the production
container needs zero test-only RPMs.
"""

from __future__ import annotations

import ctypes
import signal
import sys


def main() -> int:
    gtk = ctypes.CDLL("libgtk-3.so.0")
    glib = ctypes.CDLL("libglib-2.0.so.0")

    glib.g_set_prgname.argtypes = [ctypes.c_char_p]
    glib.g_set_prgname(b"qemu-fixture")

    gtk.gtk_init.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    gtk.gtk_init(None, None)

    gtk.gtk_window_new.argtypes = [ctypes.c_int]
    gtk.gtk_window_new.restype = ctypes.c_void_p
    win = gtk.gtk_window_new(0)

    gtk.gtk_window_set_title.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
    gtk.gtk_window_set_title(win, b"QEMU Fixture")

    gtk.gtk_window_fullscreen.argtypes = [ctypes.c_void_p]
    gtk.gtk_window_fullscreen(win)

    gtk.gtk_widget_show_all.argtypes = [ctypes.c_void_p]
    gtk.gtk_widget_show_all(win)

    # Exit cleanly on SIGTERM (sent by VmManager) or GTK delete-event (swaymsg kill).
    gobject = ctypes.CDLL("libgobject-2.0.so.0")
    cb_type = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p)
    on_destroy = cb_type(lambda _w, _d: gtk.gtk_main_quit())
    gobject.g_signal_connect_data.argtypes = [
        ctypes.c_void_p,
        ctypes.c_char_p,
        cb_type,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_int,
    ]
    gobject.g_signal_connect_data(win, b"destroy", on_destroy, None, None, 0)

    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    gtk.gtk_main()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
