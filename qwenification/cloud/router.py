"""OpenRouter-style router over self-hosted notebook providers.

The big idea (and the answer to "can you cycle Google notebooks like OpenRouter?"):

  * A Google Colab / Kaggle / SageMaker notebook is NOT publicly addressable by
    default and cannot be spawned programmatically without OAuth + billing glue.
    So instead of the exe driving the notebooks directly, YOU run a small proxy
    notebook (see cloud/*.ipynb) that boots ComfyUI inside the free GPU VM and
    exposes it through a public tunnel URL (ngrok / cloudflared / vscode tunnel).
  * You paste those URLs into Settings. The router then treats each one like an
    OpenRouter "model endpoint": health-check, priority order, cooldown on
    failure, and automatic failover mid-job for every remaining provider.

Job lifecycle:
  submit -> poll history -> on provider death, re-submit the SAME workflow to the
  next provider (uploads are replayed per provider since input files live in each
  ComfyUI instance's own input dir).
"""
import os
import threading
import time

from .provider import Provider, ProviderError


class JobEvent(object):
    """Simple observable state container the UI polls."""

    def __init__(self, task_id, params):
        self.task_id = task_id
        self.params = params
        self.status = "queued"      # queued|running|retrying|done|error|cancelled
        self.provider = None        # provider id currently handling the job
        self.progress = 0.0         # 0..1 coarse progress
        self.message = ""
        self.outputs = []           # local file paths on success
        self.error = None
        self.cancelled = False
        self._lock = threading.Lock()

    def set(self, **kw):
        with self._lock:
            for k, v in kw.items():
                setattr(self, k, v)

    def snapshot(self):
        with self._lock:
            return dict(status=self.status, provider=self.provider,
                        progress=self.progress, message=self.message,
                        outputs=list(self.outputs), error=self.error,
                        task_id=self.task_id)


class Router(object):
    def __init__(self, config):
        self.config = config
        self._cooldowns = {}   # pid -> epoch when provider becomes eligible again
        self._last_error = {}
        self._jobs = []

    # ------------------------------------------------------------- providers
    def providers(self):
        out = []
        for p in self.config.providers:
            if not p.get("enabled", True) or not p.get("base_url"):
                continue
            out.append(Provider(p["id"], p["base_url"], p.get("api_key", ""),
                                p.get("priority", 99)))
        out.sort(key=lambda x: x.priority)
        return out

    def _eligible(self, prov, now):
        return now >= self._cooldowns.get(prov.id, 0.0)

    def mark_dead(self, prov, err):
        cool = self.config.data["failover"].get("cooldown_s", 120)
        self._cooldowns[prov.id] = time.time() + cool
        self._last_error[prov.id] = str(err)

    def status_table(self):
        """Live rows for the UI's Providers panel."""
        rows = []
        now = time.time()
        allp = sorted(self.config.providers, key=lambda p: p.get("priority", 99))
        for cfgp in allp:
            row = {"id": cfgp["id"], "enabled": cfgp.get("enabled", True),
                   "configured": bool(cfgp.get("base_url")),
                   "state": "off", "detail": "", "queue": ""}
            if not row["enabled"]:
                row["state"] = "disabled"
            elif not row["configured"]:
                row["state"] = "no url"
            elif now < self._cooldowns.get(cfgp["id"], 0.0):
                row["state"] = "cooling %.0fs" % (self._cooldowns[cfgp["id"]] - now)
                row["detail"] = self._last_error.get(cfgp["id"], "")[:80]
            else:
                row["state"] = "checking"
            rows.append(row)
        return rows

    def probe_all(self, callback=None):
        """Health-check configured providers off-thread; callback(rows)."""
        def work():
            rows = self.status_table()
            for row in rows:
                if row["state"] != "checking":
                    continue
                prov = Provider(row["id"], self.config.provider(row["id"])["base_url"],
                                self.config.provider(row["id"]).get("api_key", ""))
                try:
                    info = prov.health(timeout=self.config.data["failover"].get("health_timeout_s", 6))
                    row["state"] = "online"
                    row["detail"] = "%s %s" % (info.get("gpu", "?"), "comfy" if info.get("comfy") else "")
                    q = prov.queue_len()
                    row["queue"] = "%s/%s" % (q.get("running", 0), q.get("pending", 0))
                except ProviderError as e:
                    self.mark_dead(prov, e)
                    row["state"] = "offline"
                    row["detail"] = str(e)[:80]
            if callback:
                callback(rows)
        t = threading.Thread(target=work)
        t.daemon = True
        t.start()
        return t

    # ------------------------------------------------------------------ jobs
    def submit(self, task_id, params, workflow_builder, uploader=None):
        """workflow_builder(provider_name)->comfy json; uploader(prov, wf)->wf
        (uploads any referenced files and returns rewritten workflow)."""
        ev = JobEvent(task_id, params)
        self._jobs.append(ev)
        t = threading.Thread(target=self._run, args=(ev, workflow_builder, uploader))
        t.daemon = True
        t.start()
        return ev

    def _run(self, ev, workflow_builder, uploader):
        fc = self.config.data["failover"]
        max_attempts = fc.get("max_attempts", 3)
        poll = self.config.data.get("poll_interval_s", 3.0)
        providers = self.providers()
        if not providers:
            ev.set(status="error",
                   error="No providers configured. Open Settings and paste a notebook "
                         "tunnel URL (see Help tab), or enable a provider.")
            return

        attempts = 0
        last_err = None
        tried = set()
        while attempts < max_attempts and not ev.cancelled:
            now = time.time()
            prov = None
            for p in providers:
                if p.id not in tried and self._eligible(p, now):
                    prov = p
                    break
            if prov is None:
                # everything cooling: wait once then ignore cooldowns (better than failing)
                if attempts == 0:
                    ev.set(status="retrying", message="All providers busy/offline, waiting...")
                    time.sleep(min(15.0, fc.get("cooldown_s", 120) / 4.0))
                    continue
                break

            tried.add(prov.id)
            attempts += 1
            ev.set(status="running", provider=prov.id, progress=0.05,
                   message="Submitting to %s (attempt %d/%d)" % (prov.id, attempts, max_attempts))
            try:
                prov.health(timeout=fc.get("health_timeout_s", 6))
                wf = workflow_builder(prov.id)
                if uploader:
                    ev.set(message="Uploading inputs to %s..." % prov.id, progress=0.1)
                    wf = uploader(prov, wf)
                pid = prov.submit(wf)
                self._poll_until_done(ev, prov, pid, poll)
                if ev.status == "done":
                    return
                last_err = ev.error or "job failed on %s" % prov.id
                # deterministic comfy errors shouldn't hop providers — check flag
                if getattr(ev, "_no_retry", False):
                    ev.set(status="error", error=last_err)
                    return
            except ProviderError as e:
                self.mark_dead(prov, e)
                last_err = "%s: %s" % (prov.id, e)
                ev._cooldown_note = True
            except Exception as e:  # bug-safe: treat as provider failure
                last_err = "%s: %s" % (prov.id, e)

            if not ev.cancelled:
                ev.set(status="retrying", message="Failed on %s -> trying next provider (%s)"
                       % (prov.id, last_err))

        if ev.cancelled:
            ev.set(status="cancelled", message="Cancelled")
        else:
            ev.set(status="error", error="All providers failed. Last error: %s" % last_err)

    def _poll_until_done(self, ev, prov, prompt_id, poll):
        deadline = time.time() + 60 * 60  # 1h hard cap per provider
        seen_progress = False
        while time.time() < deadline:
            if ev.cancelled:
                return
            try:
                hist = prov.history(prompt_id)
            except ProviderError as e:
                # provider died mid-job: bubble up so router can failover
                raise
            if hist.get("error"):
                ev._no_retry = True  # workflow itself errored; hopping won't help
                ev.set(status="error", error=str(hist["error"])[:400])
                return
            outputs = self._extract_outputs(hist, prompt_id)
            if outputs is not None:
                ev.set(progress=0.9, message="Downloading results from %s..." % prov.id)
                dests = []
                base = self.config.output_dir
                for i, o in enumerate(outputs):
                    name = o["filename"].replace("/", "_").replace("\\", "_")
                    dest = os.path.join(base, "%s_%s_%d_%s" % (
                        time.strftime("%Y%m%d-%H%M%S"), ev.task_id, i, name))
                    prov.download({"filename": o["filename"],
                                   "subfolder": o.get("subfolder", ""),
                                   "type": o.get("type", "output")}, dest)
                    dests.append(dest)
                ev.set(status="done", progress=1.0, outputs=dests,
                       message="Done on %s" % prov.id)
                return
            if not seen_progress:
                ev.set(progress=min(0.8, ev.progress + 0.05),
                       message="Generating on %s..." % prov.id)
            time.sleep(poll)
        ev._no_retry = True
        ev.set(status="error", error="Timed out waiting for %s" % prov.id)

    @staticmethod
    def _extract_outputs(hist, prompt_id):
        """Return list of {filename,subfolder,type} when done, else None."""
        entry = hist.get(prompt_id)
        # some proxies unwrap already: {"outputs": {...}}
        if entry is None and "outputs" in hist:
            entry = hist
        if entry is None:
            return None
        outs = []
        for node_out in entry.get("outputs", {}).values():
            for kind in ("images", "gifs", "videos"):
                for item in node_out.get(kind, []):
                    outs.append(item)
        if outs:
            return outs
        # a prompt with no outputs but present history = finished weirdly
        if "outputs" in entry:
            return []
        return None

