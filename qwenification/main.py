"""Qwenification entry point.

Run from source:  python main.py
Built as exe:     see build_exe.bat (PyInstaller, Python 3.8.x = last Win7 line)
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)  # parent of the qwenification package
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


def _fix_ssl_for_win7():
    """Win7 ships old system TLS; if a modern bundled cert store exists use it."""
    if not sys.platform.startswith("win"):
        return
    try:
        import ssl
        ca = os.path.join(HERE, "cacert.pem")
        if os.path.exists(ca):
            try:
                ssl._create_default_https_context = lambda: _ctx_with_ca(ca)
            except Exception:
                pass
    except Exception:
        pass


def _ctx_with_ca(ca):
    import ssl
    ctx = ssl.create_default_context(cafile=ca)
    # Win7 Schannel can't do TLS1.3; allow down to TLS1.2 which Colab/Kaggle support
    try:
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    except Exception:
        pass
    return ctx


def main():
    _fix_ssl_for_win7()
    from qwenification.ui.app import App
    app = App()
    app.mainloop()


if __name__ == "__main__":
    main()
