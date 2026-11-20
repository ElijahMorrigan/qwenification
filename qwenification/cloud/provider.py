"""Provider client: speaks a tiny REST protocol that every cloud notebook implements.

Protocol (all JSON, base_url = the public tunnel URL of your running notebook):

  GET  {base}/health            -> {"ok": true, "name": "kaggle-t4", "gpu": "T4",
                                    "comfy": true}
  POST {base}/upload            multipart form field "file" -> {"name": "<comfy input name>"}
  POST {base}/prompt            {"workflow": {...}}          -> {"prompt_id": "..."}
  GET  {base}/history/{pid}     -> comfy history entry or {} while running;
                                   {"error": "..."} if it failed
  GET  {base}/view?filename=..&subfolder=..&type=output  -> raw bytes
  GET  {base}/queue             -> {"running": n, "pending": m}   (optional)

This module is stdlib-only (urllib) so it runs on Python 2.7-style constrained
environments too and needs no pip installs in the exe.
"""
import json
import mimetypes
import os
import socket
import ssl
import uuid
try:
    from urllib.request import Request, urlopen
    from urllib.error import URLError, HTTPError
    from urllib.parse import urlencode
except ImportError:  # pragma: no cover - py2 safety net
    from urllib2 import Request, urlopen, URLError, HTTPError
    from urllib import urlencode


class ProviderError(Exception):
    pass


class Provider(object):
    def __init__(self, pid, base_url, api_key="", priority=99):
        self.id = pid
        self.base_url = (base_url or "").rstrip("/")
        self.api_key = api_key
        self.priority = priority
        self.dead_until = 0.0  # epoch seconds; set by router on failure

    @property
    def configured(self):
        return bool(self.base_url)

    # ------------------------------------------------------------------ http
    def _req(self, method, path, data=None, headers=None, timeout=30):
        url = self.base_url + path
        hdrs = dict(headers or {})
        if self.api_key:
            hdrs["X-Api-Key"] = self.api_key
        req = Request(url, data=data, headers=hdrs)
        # py2/old-openssl friendly: don't force TLS version here; env can adjust
        try:
            resp = urlopen(req, timeout=timeout)
            body = resp.read()
            code = resp.getcode()
        except HTTPError as e:
            raise ProviderError("HTTP %s from %s: %s" % (e.code, url, _safe_read(e)))
        except (URLError, socket.timeout, socket.error, ssl.SSLError) as e:
            raise ProviderError("cannot reach %s (%s)" % (url, e))
        if code >= 400:
            raise ProviderError("HTTP %s from %s" % (code, url))
        return body

    def _get_json(self, path, timeout=30):
        return json.loads(self._req("GET", path, timeout=timeout).decode("utf-8"))

    def _post_json(self, path, obj, timeout=60):
        data = json.dumps(obj).encode("utf-8")
        return json.loads(self._req("POST", path, data=data,
                                    headers={"Content-Type": "application/json"},
                                    timeout=timeout).decode("utf-8"))

    # ------------------------------------------------------------- protocol
    def health(self, timeout=6):
        info = self._get_json("/health", timeout=timeout)
        if not info.get("ok"):
            raise ProviderError("provider reports not ok: %s" % info)
        return info

    def upload(self, filepath, timeout=300):
        """Multipart upload; returns the name to reference inside workflows."""
        fname = os.path.basename(filepath)
        boundary = "----qwen%s" % uuid.uuid4().hex
        ctype = mimetypes.guess_type(fname)[0] or "application/octet-stream"
        with open(filepath, "rb") as f:
            content = f.read()
        parts = []
        parts.append(("--" + boundary).encode())
        parts.append(('Content-Disposition: form-data; name="file"; filename="%s"' % fname).encode())
        parts.append(("Content-Type: %s" % ctype).encode())
        parts.append(b"")
        parts.append(content)
        parts.append(("--" + boundary + "--").encode())
        parts.append(b"")
        body = b"\r\n".join(parts)
        out = self._req("POST", "/upload", data=body,
                        headers={"Content-Type": "multipart/form-data; boundary=" + boundary},
                        timeout=timeout)
        return json.loads(out.decode("utf-8"))["name"]

    def submit(self, workflow, timeout=60):
        res = self._post_json("/prompt", {"workflow": workflow}, timeout=timeout)
        if "error" in res:
            raise ProviderError(res["error"])
        return res["prompt_id"]

    def history(self, prompt_id, timeout=30):
        return self._get_json("/history/%s" % prompt_id, timeout=timeout)

    def queue_len(self, timeout=15):
        try:
            return self._get_json("/queue", timeout=timeout)
        except ProviderError:
            return {"running": 0, "pending": 0}

    def download(self, params, dest_path, timeout=600):
        qs = urlencode(params)
        data = self._req("GET", "/view?" + qs, timeout=timeout)
        tmp = dest_path + ".part"
        with open(tmp, "wb") as f:
            f.write(data)
        if os.path.exists(dest_path):
            os.remove(dest_path)
        os.rename(tmp, dest_path)
        return dest_path

    def __repr__(self):
        return "Provider(%s,%s)" % (self.id, self.base_url or "<unconfigured>")


def _safe_read(e):
    try:
        return e.read()[:200].decode("utf-8", "replace")
    except Exception:
        return ""
