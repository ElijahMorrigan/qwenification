"""Embedded browser for Win7 without installing anything.

Strategy (in order):
 1. CEF Python 3.x — bundled into the exe if present at build time (best option,
    works on Win7 SP1, ships its own Chromium). Optional dependency: `pip install
    cefpython3` BEFORE running build_exe.bat and it gets picked up automatically.
 2. IE WebBrowser ActiveX via comtypes (pip install comtypes before building;
    works on Win7 with the built-in IE11, no runtime installs).
 3. Fallback: open results in the user's default external player/browser.
"""
import os
import sys
import subprocess
import tkinter as tk


def is_windows():
    return sys.platform.startswith("win")


def open_externally(path_or_url):
    if is_windows():
        os.startfile(path_or_url)  # noqa
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path_or_url])
    else:
        subprocess.Popen(["xdg-open", path_or_url])


class FrameHost(object):
    """Common interface: .widget (tkinter widget or frame), .load(url), .shutdown()."""

    def __init__(self, parent):
        self.parent = parent
        self.widget = None

    def load(self, url):
        raise NotImplementedError

    def shutdown(self):
        pass


class ExternalHost(FrameHost):
    """No embedded browser: show a panel with an 'Open' button."""

    def __init__(self, parent):
        FrameHost.__init__(self, parent)
        self.last_url = ""
        f = tk.Frame(parent, bg="#1e1f26")
        tk.Label(f, text="Preview unavailable on this system.\nResults are saved to your output folder.",
                 fg="#aab", bg="#1e1f26", justify="left").pack(pady=20)
        self.btn = tk.Button(f, text="Open last result", command=self._open,
                             bg="#333a4d", fg="#eee")
        self.btn.pack()
        self.widget = f

    def _open(self):
        if self.last_url:
            try:
                open_externally(self.last_url)
            except Exception:
                pass

    def load(self, url):
        self.last_url = url
        try:
            open_externally(url)
        except Exception:
            pass


class ComtypesIEHost(FrameHost):
    """Embed the stock WebBrowser ActiveX control into a tkinter frame.

    Requires comtypes *at build time* (it gets frozen into the exe); nothing
    has to be installed on the target machine.
    """

    def __init__(self, parent):
        FrameHost.__init__(self, parent)
        import comtypes.client as cc
        self._module = cc.GetModule("Shell.Explorer")
        self.frame = tk.Frame(parent, bg="#111")
        self.frame.pack(fill="both", expand=True)
        self.frame.update_idletasks()
        import ctypes
        hwnd_parent = ctypes.windll.user32.GetParent(self.frame.winfo_id())
        self.control = cc.CreateControl("Shell.Explorer", hwndParent=hwnd_parent)
        self.widget = self.frame

    def load(self, url):
        try:
            self.control.Navigate(url)
        except Exception:
            open_externally(url)

    def shutdown(self):
        try:
            self.control = None
        except Exception:
            pass


def make_host(parent):
    """Return best available FrameHost. Never raises."""
    if is_windows():
        # 1) CEF python if it was bundled at build time
        try:
            from .cef_host import CefHost
            return CefHost(parent)
        except Exception:
            pass
        # 2) IE ActiveX via comtypes (frozen into exe if installed at build)
        try:
            return ComtypesIEHost(parent)
        except Exception:
            pass
    # 3) external opener fallback
    return ExternalHost(parent)
