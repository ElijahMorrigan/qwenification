"""Qwenification configuration.

Single JSON file living next to the executable (or in %APPDATA% when frozen).
Windows 7 friendly: pure stdlib, no external deps.
"""
import json
import os
import sys

APP_NAME = "Qwenification"
VERSION = "0.1.0"


def app_data_dir():
    """Return a per-user writable directory that works on Win7 and Linux dev."""
    if sys.platform.startswith("win"):
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
        path = os.path.join(base, APP_NAME)
    else:
        path = os.path.join(os.path.expanduser("~"), ".config", APP_NAME)
    try:
        os.makedirs(path, exist_ok=True)
    except OSError:
        path = os.path.abspath(".")
    return path


DEFAULT_CONFIG = {
    # Order matters: the router tries providers top-to-bottom (OpenRouter-style failover).
    "providers": [
        {
            "id": "kaggle",
            "enabled": True,
            # Paste the URL of the proxy from a running Kaggle kernel that executes cloud/comfy_kernel.py
            "base_url": "",
            "api_key": "",           # optional custom token set inside the kernel
            "priority": 1,
        },
        {
            "id": "colab",
            "enabled": True,
            # ngrok URL -> tunnel -> cloud/colab_proxy.ipynb
            "base_url": "",
            "api_key": "",
            "priority": 2,
        },
        {
            "id": "sage",
            "enabled": True,
            # VS Code / Cursor remote-tunnel URL -> cloud/sage_maker_proxy.ipynb
            "base_url": "",
            "api_key": "",
            "priority": 3,
        },
        {
            "id": "local",
            "enabled": False,       # opt-in: point at your own ComfyUI on LAN
            "base_url": "http://127.0.0.1:8188",
            "api_key": "",
            "priority": 9,
        },
    ],
    "failover": {
        "health_timeout_s": 6,
        "max_attempts": 3,          # how many distinct providers one job may hop across
        "cooldown_s": 120,          # dead provider is skipped for this long
    },
    "output_dir": "",               # empty -> <appdata>/outputs
    "poll_interval_s": 3.0,
    "last_model": {},               # per-task remembered model ids
}


class Config(object):
    def __init__(self):
        self.path = os.path.join(app_data_dir(), "config.json")
        self.data = json.loads(json.dumps(DEFAULT_CONFIG))  # deep copy
        self.load()

    def load(self):
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                user = json.load(f)
            self._merge(self.data, user)
        except (IOError, OSError, ValueError):
            pass

    def save(self):
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.data, f, indent=2)
        if os.path.exists(self.path):
            os.remove(self.path)
        os.rename(tmp, self.path)

    @staticmethod
    def _merge(dst, src):
        for k, v in src.items():
            if isinstance(v, dict) and isinstance(dst.get(k), dict):
                Config._merge(dst[k], v)
            else:
                dst[k] = v

    # convenience accessors -------------------------------------------------
    @property
    def providers(self):
        return self.data["providers"]

    @property
    def output_dir(self):
        d = self.data.get("output_dir") or os.path.join(app_data_dir(), "outputs")
        try:
            os.makedirs(d, exist_ok=True)
        except OSError:
            pass
        return d

    def provider(self, pid):
        for p in self.data["providers"]:
            if p["id"] == pid:
                return p
        return None
