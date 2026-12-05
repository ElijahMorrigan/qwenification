# Qwenification

**Local front-end, cloud GPU back-end.** A single `.exe` for Windows 7 (and 10/11)
that gives you a ComfyUI media studio — Text→Video, Image→Video, Video→Video,
Text→Image, Image→Image, Video Editor, Image Editor, Video Extender — with the
heavy GPU work farmed out to **your own free Google Colab / Kaggle / SageMaker
notebooks**, pooled and fail-overed **OpenRouter-style**.

MIT licensed. Open source, stdlib-only Python — no pip installs needed to run it.

```
┌─────────────── Qwenification.exe (Win7, no deps) ───────────────┐
│  tkinter UI ── engine ── ROUTER ──┬── kaggle   (priority 1)     │
│  ffmpeg native edits (free/local) ├── colab    (priority 2)     │
│  output folder + preview          ├── sagemaker(priority 3)     │
│                                   └── local ComfyUI (opt-in)   │
└─────────── HTTPS via ngrok/cloudflared tunnels ─────────────────┘
```

## Can you really "cycle Google notebooks like OpenRouter"?

Short answer: **yes in effect, no by direct API control** — and this project is
built around that reality.

* OpenRouter works because every upstream LLM exposes a *stable HTTP API with an
  API key*. Colab/Kaggle do not: their VMs are private, non-addressable, expire
  on idle, and their ToS forbid bots logging into your Google account to spawn
  always-on GPU sessions ("omnirouter"-style bridges exist for *LLM APIs*, but
  none can legally conjure a Colab session for you).
* The compliant trick: **you** start a notebook once from the ready-made files in
  [`qwenification/cloud/`](qwenification/cloud) (`colab_proxy.ipynb`,
  `comfy_kernel.py`, `sagemaker_studio.ipynb`). Each boots ComfyUI inside the
  free GPU VM and prints a public URL (cloudflared quick tunnel — no signup).
* Paste those URLs into Settings → Providers. From then on the router treats
  them exactly like OpenRouter model endpoints: health checks, priority order,
  cooldown after failure, and **automatic mid-job failover** — if provider #1
  dies while rendering your video, the same workflow is re-submitted (with your
  input files re-uploaded) to provider #2, then #3. More notebooks = more uptime.

## Run from source

Python 3.6+ (stdlib only):

```
python qwenification/main.py
```

## Build the .exe (do this once, on any Windows machine)

```
build_exe.bat
```

It uses Python 3.8.10 (the last version supporting Win 7) + PyInstaller, bundles
a portable `ffmpeg.exe`, and emits `dist\Qwenification.exe`. End users just
double-click it — nothing to install.

## First run (2 minutes)

1. Open the **Help** tab — it has copy-paste recipes for each notebook.
2. Start one notebook (Kaggle is the most reliable free option: 30 h/week T4).
3. Copy its printed `https://…trycloudflare.com` URL into **Settings → Providers**.
4. Pick a task, write a prompt, hit Generate. Watch the queue bar hop providers
   if one goes down. Outputs land in `%APPDATA%\Qwenification\outputs`.

## Repo layout

| Path | What |
|---|---|
| `qwenification/main.py` | entry point (Win7 TLS shim included) |
| `qwenification/ui/app.py` | tkinter studio UI (tasks, queue, settings, help) |
| `qwenification/core/tasks.py` | the 8 features → ComfyUI workflow templates (override via `workflows.json`) |
| `qwenification/core/engine.py` | param plumbing, uploads, native ffmpeg ops |
| `qwenification/cloud/router.py` | OpenRouter-style scheduler + failover |
| `qwenification/cloud/provider.py` | REST protocol client (stdlib urllib) |
| `qwenification/cloud/*.ipynb|.py` | the notebook proxies you paste into Colab/Kaggle/Sage |
| `qwenification/tools/media.py` | bundled-ffmpeg wrapper + local preview server |

## Notes & honest limits

* Free-tier GPUs die after ~90 min idle (Colab) or per-session (Kaggle) — that's
  exactly what the failover pool is for; keep 2–3 notebooks as backup nodes.
* Default workflows are AnimateDiff/SD1.5 style so they run on a T4. Drop Wan2.1
  or Hunyuan graphs into `%APPDATA%\Qwenification\workflows.json` when your
  notebook has them installed — the app picks them up automatically.
* Video Editor (trim/speed/resize/frames/stabilize) runs **locally via bundled
  ffmpeg** — zero GPU quota spent.
* Tunnel URLs change per session; the app pings providers and tells you which
  ones need a fresh paste.
