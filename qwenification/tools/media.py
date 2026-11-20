"""Native media tools: ffmpeg wrapper + local HTTP preview server.

ffmpeg.exe is bundled next to the app (see build_exe.bat). If it's missing we
degrade gracefully and tell the user. Used for Video Editor / Image crop /
frame extraction so those features cost zero cloud GPU time.
"""
import os
import re
import subprocess
import sys
import threading


def _here():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def ffmpeg_path():
    for cand in (os.path.join(_here(), "ffmpeg.exe"),
                 os.path.join(_here(), "ffmpeg")):
        if os.path.exists(cand):
            return cand
    from shutil import which  # last resort: PATH lookup
    return which("ffmpeg")


HAVE_FFMPEG = ffmpeg_path() is not None


class FFmpegError(Exception):
    pass


def run_ffmpeg(args, timeout=600):
    exe = ffmpeg_path()
    if not exe:
        raise FFmpegError("ffmpeg.exe not found next to Qwenification. "
                          "Drop it in the app folder (see README).")
    cmd = [exe, "-hide_banner", "-y"] + args
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        out, err = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        p.kill()
        raise FFmpegError("ffmpeg timed out")
    if p.returncode != 0:
        raise FFmpegError(err.decode("utf-8", "replace")[-500:])
    return out


def probe(path):
    """Return {'w','h','fps','duration'} by parsing `ffmpeg -i` stderr."""
    exe = ffmpeg_path()
    if not exe:
        raise FFmpegError("ffmpeg missing")
    p = subprocess.Popen([exe, "-hide_banner", "-i", path],
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    _, err = p.communicate()
    text = err.decode("utf-8", "replace")
    info = {"w": 0, "h": 0, "fps": 30.0, "duration": 0.0}
    m = re.search(r"(\d{2,5})x(\d{2,5})", text)
    if m:
        info["w"], info["h"] = int(m.group(1)), int(m.group(2))
    m = re.search(r"([\d.]+) fps", text)
    if m:
        info["fps"] = float(m.group(1))
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", text)
    if m:
        info["duration"] = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    return info


# ------------------------------------------------------------------ editors
def video_trim(src, dst, start, end):
    run_ffmpeg(["-ss", str(start), "-to", str(end), "-i", src, "-c", "copy", dst])
    return dst


def video_speed(src, dst, factor):
    vf = "setpts=%.4f*PTS" % (1.0 / float(factor))
    af = "atempo=%.2f" % max(0.5, min(2.0, float(factor)))
    run_ffmpeg(["-i", src, "-vf", vf, "-af", af, dst])
    return dst


def video_resize(src, dst, w, h):
    run_ffmpeg(["-i", src, "-vf", "scale=%d:%d" % (int(w), int(h)), dst])
    return dst


def video_concat(srcs, dst):
    lst = dst + ".list.txt"
    with open(lst, "w") as f:
        for s in srcs:
            f.write("file '%s'\n" % os.path.abspath(s).replace("'", "'\\''"))
    run_ffmpeg(["-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", dst])
    os.remove(lst)
    return dst


def video_extract_frames(src, dst_dir, fps=1):
    if not os.path.isdir(dst_dir):
        os.makedirs(dst_dir)
    pattern = os.path.join(dst_dir, "frame_%04d.png")
    run_ffmpeg(["-i", src, "-vf", "fps=%s" % fps, pattern])
    return sorted(os.path.join(dst_dir, n) for n in os.listdir(dst_dir))


def image_crop(src, dst, x, y, w, h):
    run_ffmpeg(["-i", src, "-vf",
                "crop=%d:%d:%d:%d" % (int(w), int(h), int(x), int(y)), dst])
    return dst


def image_scale(src, dst, w, h):
    run_ffmpeg(["-i", src, "-vf", "scale=%d:%d" % (int(w), int(h)), dst])
    return dst


# ------------------------------------------------------- local preview server
class PreviewServer(object):
    """Serves generated files to any browser/webview over 127.0.0.1 only."""

    def __init__(self, root_dir):
        self.root = root_dir
        self._httpd = None
        self._port = None
        self.thread = None

    def start(self):
        if self._httpd:
            return self.url()
        from http.server import SimpleHTTPRequestHandler
        try:
            from http.server import ThreadingHTTPServer
        except ImportError:  # pragma: no cover
            from socketserver import ThreadingMixIn
            from http.server import HTTPServer

            class ThreadingHTTPServer(ThreadingMixIn, HTTPServer):
                daemon_threads = True

        outer = self

        class Handler(SimpleHTTPRequestHandler):
            def translate_path(self, path):
                rel = path.split("?", 1)[0].split("#", 1)[0].lstrip("/")
                return os.path.join(outer.root, *rel.split("/"))

            def log_message(self, fmt, *args):
                pass  # silence

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._port = self._httpd.server_address[1]
        self.thread = threading.Thread(target=self._httpd.serve_forever)
        self.thread.daemon = True
        self.thread.start()
        return self.url()

    def url(self, relpath=None):
        if self._port is None:
            return None
        base = "http://127.0.0.1:%d/" % self._port
        return base + (relpath or "")

    def stop(self):
        if self._httpd:
            self._httpd.shutdown()
            self._httpd = None
