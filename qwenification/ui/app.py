"""Qwenification desktop UI (tkinter, stdlib-only, Win7-safe).

Layout: left task list | center parameter form + preview | bottom job queue.
All cloud work goes through core.engine -> cloud.router with automatic failover.
"""
import json
import os
import random
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from ..core.config import Config, APP_NAME, VERSION
from ..core import engine as E
from ..tools import media
from ..tools.webview import make_host, open_externally

BG = "#17181d"
BG2 = "#1e1f26"
FG = "#d8dbe6"
ACCENT = "#5b8dee"
DONE_FG = "#7fd18a"
ERR_FG = "#ef7b7b"

SIZES = ["512x512", "768x432", "832x480", "1024x576", "1280x720", "512x768"]


class App(tk.Tk):
    def __init__(self):
        tk.Tk.__init__(self)
        self.title("%s %s - local front-end, cloud GPU back-end" % (APP_NAME, VERSION))
        self.geometry("1180x760")
        self.configure(bg=BG)
        try:
            self.tk.call("tk", "scaling", 1.2)
        except Exception:
            pass

        self.cfg = Config()
        self.router = E.get_router(self.cfg)
        self.preview = media.PreviewServer(self.cfg.output_dir)
        self.preview.start()

        self.jobs = []          # list of JobEvent
        self.active_job = None
        self._inputs = {}       # task_id -> local file path chosen by user
        self.current_task = None

        self._build_style()
        self._build_layout()
        self.select_task("txt2vid")
        self.router.probe_all(self._on_probe)
        self.after(1000, self._tick_jobs)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    # ------------------------------------------------------------- chrome
    def _build_style(self):
        st = ttk.Style(self)
        try:
            st.theme_use("clam")
        except Exception:
            pass
        st.configure(".", background=BG, foreground=FG, fieldbackground=BG2)
        st.configure("TFrame", background=BG)
        st.configure("TLabel", background=BG, foreground=FG)
        st.configure("TButton", background="#2a2d38", foreground=FG, borderwidth=0)
        st.map("TButton", background=[("active", "#39405a")])
        st.configure("Accent.TButton", background=ACCENT, foreground="#fff")
        st.map("Accent.TButton", background=[("active", "#4477dd")])
        st.configure("Treeview", background=BG2, fieldbackground=BG2,
                     foreground=FG, rowheight=26, borderwidth=0)
        st.configure("Treeview.Heading", background=BG, foreground=FG)
        st.configure("TNotebook", background=BG)
        st.configure("TNotebook.Tab", background=BG2, foreground=FG)
        st.configure("Horizontal.TProgressbar", background=ACCENT, troughcolor=BG2)

    def _build_layout(self):
        top = ttk.Frame(self)
        top.pack(fill="x", padx=10, pady=(8, 4))
        tk.Label(top, text="Qwenification", font=("Segoe UI", 16, "bold"),
                 bg=BG, fg=ACCENT).pack(side="left")
        tk.Label(top, text="ComfyUI in the cloud, one click away", font=("Segoe UI", 9),
                 bg=BG, fg="#8890a4").pack(side="left", padx=10, pady=(6, 0))
        ttk.Button(top, text="Providers / Settings", command=self.open_settings).pack(side="right")
        ttk.Button(top, text="Open outputs", command=lambda: open_externally(self.cfg.output_dir)).pack(side="right", padx=6)

        body = ttk.Frame(self)
        body.pack(fill="both", expand=True, padx=10)

        # left: task list
        left = tk.Frame(body, bg=BG2, width=210)
        left.pack(side="left", fill="y")
        left.pack_propagate(False)
        tk.Label(left, text="TASKS", bg=BG2, fg="#8890a4", font=("Segoe UI", 8, "bold")).pack(anchor="w", padx=12, pady=(10, 4))
        self.task_btns = {}
        for t in E.tasks_mod.TASKS:
            b = tk.Button(left, text="%s  %s" % (t["icon"], t["name"]), anchor="w",
                          bd=0, bg=BG2, fg=FG, activebackground="#2a2d3a",
                          activeforeground="#fff", font=("Segoe UI", 10),
                          command=lambda tid=t["id"]: self.select_task(tid))
            b.pack(fill="x", padx=6, pady=1, ipady=5)
            self.task_btns[t["id"]] = b

        # right: form + preview
        right = tk.Frame(body, bg=BG)
        right.pack(side="left", fill="both", expand=True, padx=(10, 0))
        self.form = tk.Frame(right, bg=BG)
        self.form.pack(fill="x")
        self.preview_frame = tk.Frame(right, bg="#101116")
        self.preview_frame.pack(fill="both", expand=True, pady=8)
        self.host = make_host(self.preview_frame)

        # bottom: job queue
        bottom = tk.Frame(self, bg=BG)
        bottom.pack(fill="x", padx=10, pady=(0, 8))
        cols = ("task", "status", "provider", "msg", "out")
        self.tree = ttk.Treeview(bottom, columns=cols, show="headings", height=5)
        widths = {"task": 110, "status": 90, "provider": 90, "msg": 480, "out": 280}
        for c in cols:
            self.tree.heading(c, text=c.capitalize())
            self.tree.column(c, width=widths[c], anchor="w")
        self.tree.pack(fill="x")
        self.tree.bind("<Double-1>", self._open_selected_output)
        self.bar = ttk.Progressbar(bottom, orient="horizontal", mode="determinate")
        self.bar.pack(fill="x", pady=(4, 0))

    # ------------------------------------------------------------- forms
    def clear_form(self):
        for w in self.form.winfo_children():
            w.destroy()
        self.form_vars = {}

    def add_row(self, label, widget, row):
        tk.Label(self.form, text=label, bg=BG, fg="#aab0c2",
                 font=("Segoe UI", 9), width=12, anchor="w").grid(
            row=row, column=0, sticky="w", pady=3, padx=(0, 6))
        widget.grid(row=row, column=1, sticky="we", pady=3)
        return widget

    def entry(self, key, row, value="", width=64):
        e = tk.Entry(self.form, bg=BG2, fg=FG, insertbackground=FG,
                     relief="flat", font=("Consolas", 10), width=width)
        e.insert(0, value)
        self.form_vars[key] = e
        self.add_row(key.replace("_", " ").capitalize(), e, row)
        return e

    def combo(self, key, row, values, current=None):
        cb = ttk.Combobox(self.form, values=values, state="readonly", width=20)
        cb.set(current if current in values else (current or values[0]))
        self.form_vars[key] = cb
        self.add_row(key.replace("_", " ").capitalize(), cb, row)
        return cb

    def file_picker(self, key, row, patterns, kinds):
        fr = tk.Frame(self.form, bg=BG)
        var = tk.StringVar(value=self._inputs.get(key, ""))
        self.form_vars[key] = var
        e = tk.Entry(fr, textvariable=var, bg=BG2, fg=FG, insertbackground=FG,
                     relief="flat", font=("Consolas", 9), width=48)
        e.pack(side="left")

        def pick():
            p = filedialog.askopenfilename(filetypes=list(zip(kinds, patterns)) + [("All", "*.*")])
            if p:
                var.set(p)
                self._inputs[key] = p
                self.show_preview_file(p)
        tk.Button(fr, text="Browse...", bd=0, bg="#2a2d38", fg=FG,
                  activebackground="#39405a", command=pick).pack(side="left", padx=4)
        self.add_row(key.capitalize(), fr, row)
        return fr

    def select_task(self, tid):
        self.current_task = tid
        for k, b in self.task_btns.items():
            b.configure(bg=("#2a3550" if k == tid else BG2))
        self.clear_form()
        getattr(self, "form_" + tid)()
        self.show_last_output_for(tid)

    # ---- individual forms --------------------------------------------------
    def _seed_row(self, row):
        r = tk.IntVar(value=random.randint(1, 2 ** 31))
        e = tk.Entry(self.form, textvariable=r, bg=BG2, fg=FG,
                     insertbackground=FG, relief="flat", width=14, font=("Consolas", 10))
        e.grid(row=row, column=3, sticky="w", padx=8)
        tk.Label(self.form, text="seed", bg=BG, fg="#8890a4").grid(row=row, column=4, sticky="w")
        self.form_vars["seed"] = r

    def _prompt_rows(self, negative=False):
        self.entry("prompt", 0, self.cfg.data["last_model"].get(self.current_task + ":prompt", ""))
        if negative:
            self.entry("negative", 1, "")

    def form_txt2vid(self):
        self._prompt_rows()
        self.combo("model", 2, E.video_models())
        self.combo("size", 3, SIZES, "832x480")
        self.combo("duration", 4, ["2", "3", "4", "6", "8"], "4")
        self.combo("fps", 5, ["8", "12", "16", "24"], "12")
        self._seed_row(6)
        self._generate_button()

    def form_img2vid(self):
        self.file_picker("image", 0, ["*.png;*.jpg;*.jpeg;*.webp;*.bmp"], ["Images"])
        self.entry("prompt", 1, "")
        self.combo("model", 2, E.video_models())
        self.combo("duration", 3, ["2", "3", "4", "6"], "3")
        self.combo("fps", 4, ["8", "12", "16", "24"], "12")
        self._seed_row(5)
        self._generate_button()

    def form_vid2vid(self):
        self.file_picker("video", 0, ["*.mp4;*.mov;*.webm;*.mkv;*.avi"], ["Videos"])
        self.entry("prompt", 1, "")
        self.combo("model", 2, E.video_models())
        self.combo("strength", 3, ["0.3", "0.45", "0.6", "0.75", "0.9"], "0.6")
        self._seed_row(4)
        self._generate_button()

    def form_txt2img(self):
        self._prompt_rows(negative=True)
        self.combo("model", 2, E.checkpoints())
        self.combo("size", 3, SIZES, "1024x576")
        self.combo("steps", 4, ["20", "25", "30", "40"], "25")
        self.combo("cfg", 5, ["5.0", "7.0", "8.0", "10.0"], "7.0")
        self._seed_row(6)
        self._generate_button()

    def form_img2img(self):
        self.file_picker("image", 0, ["*.png;*.jpg;*.jpeg;*.webp;*.bmp"], ["Images"])
        self._prompt_rows_shifted(negative=True)
        self.combo("model", 3, E.checkpoints())
        self.combo("strength", 4, ["0.3", "0.5", "0.65", "0.8"], "0.65")
        self.combo("steps", 5, ["20", "25", "30"], "25")
        self._seed_row(6)
        self._generate_button()

    def _prompt_rows_shifted(self, negative=False):
        self.entry("prompt", 1, "")
        if negative:
            self.entry("negative", 2, "")

    def form_videoedit(self):
        self.file_picker("video", 0, ["*.mp4;*.mov;*.webm;*.mkv;*.avi"], ["Videos"])
        self.combo("mode", 1, E.edit_modes("videoedit"))
        tk.Label(self.form, text="(runs locally with bundled ffmpeg - no GPU needed)",
                 bg=BG, fg="#8890a4", font=("Segoe UI", 8)).grid(row=2, column=1, sticky="w")
        self._generate_button("Apply")

    def form_imageedit(self):
        self.file_picker("image", 0, ["*.png;*.jpg;*.jpeg;*.webp;*.bmp"], ["Images"])
        self.combo("mode", 1, E.edit_modes("imageedit"))
        self.combo("size", 2, SIZES, "1024x576")
        tk.Label(self.form, text="crop/resize run locally; upscale & friends use the cloud.",
                 bg=BG, fg="#8890a4", font=("Segoe UI", 8)).grid(row=3, column=1, sticky="w")
        self._generate_button("Apply")

    def form_extend(self):
        self.file_picker("video", 0, ["*.mp4;*.mov;*.webm;*.mkv;*.avi"], ["Videos"])
        self.entry("prompt", 1, "continue the scene smoothly")
        self.combo("model", 2, E.video_models())
        self.combo("duration", 3, ["2", "3", "4"], "3")
        self._seed_row(4)
        self._generate_button()

    def _generate_button(self, label="Generate"):
        btn = ttk.Button(self.form, text="\u25B6 " + label, style="Accent.TButton",
                         command=self.generate)
        btn.grid(row=0, column=5, rowspan=4, padx=14, sticky="ns")
        self.gen_btn = btn

    # ------------------------------------------------------------- actions
    def collect_params(self):
        p = {}
        for k, w in self.form_vars.items():
            if isinstance(w, tk.Entry):
                p[k] = w.get().strip()
            elif isinstance(w, ttk.Combobox):
                p[k] = w.get()
            elif isinstance(w, tk.IntVar):
                p[k] = int(w.get())
            elif isinstance(w, tk.StringVar):
                p[k] = w.get().strip()
        # normalize numeric strings from combos
        for k in ("duration", "fps", "steps"):
            if k in p:
                try:
                    p[k] = int(float(p[k]))
                except (TypeError, ValueError):
                    pass
        for k in ("cfg", "strength"):
            if k in p:
                try:
                    p[k] = float(p[k])
                except (TypeError, ValueError):
                    pass
        if not p.get("seed"):
            p["seed"] = random.randint(1, 2 ** 31)
        return p

    def generate(self):
        params = self.collect_params()
        tid = self.current_task
        # remember prompt
        self.cfg.data["last_model"][tid + ":prompt"] = params.get("prompt", "")
        self.cfg.save()
        # validate required files
        for key in ("image", "video"):
            if key in params and key in [i for i in E.task_by_id(tid)["inputs"]]:
                if not params[key] or not os.path.exists(params[key]):
                    messagebox.showwarning(APP_NAME, "Please choose a %s file first." % key)
                    return
        try:
            ev = E.submit_job(self.router, self.cfg, tid, params)
        except Exception as ex:
            messagebox.showerror(APP_NAME, str(ex))
            return
        self.jobs.append(ev)
        iid = self.tree.insert("", 0, values=(tid, ev.status, "-", ev.message, ""))
        ev._row = iid
        self.active_job = ev

    # ------------------------------------------------------------- preview
    def show_preview_file(self, path):
        try:
            rel = os.path.basename(path)
            url = self.preview.url(rel) if os.path.dirname(os.path.abspath(path)) == \
                os.path.abspath(self.cfg.output_dir) else None
            if url:
                self.host.load(url)
            else:
                self.host.load("file:///" + path.replace("\\", "/"))
        except Exception:
            pass

    def show_last_output_for(self, tid):
        pref = "_" + tid + "_"
        try:
            outs = sorted(f for f in os.listdir(self.cfg.output_dir) if pref in f)
        except OSError:
            outs = []
        if outs:
            self.host.load(self.preview.url(outs[-1]))

    def _open_selected_output(self, _ev):
        sel = self.tree.selection()
        if not sel:
            return
        vals = self.tree.item(sel[0], "values")
        out = vals[4] if len(vals) > 4 else ""
        if out and os.path.exists(out):
            open_externally(out)

    # ------------------------------------------------------------- ticking
    def _tick_jobs(self):
        for ev in self.jobs:
            snap = ev.snapshot()
            msg = snap["message"] or (snap["error"] or "")
            out = snap["outputs"][-1] if snap["outputs"] else ""
            self.tree.item(ev._row, values=(snap["task_id"], snap["status"],
                                            snap["provider"] or "-", msg[:120], out))
            if snap["status"] == "done" and not getattr(ev, "_notified", False):
                ev._notified = True
                self.bar["value"] = 100
                self.show_preview_file(snap["outputs"][-1]) if snap["outputs"] else None
            elif snap["status"] in ("running", "retrying", "queued"):
                self.bar["value"] = snap["progress"] * 100
            elif snap["status"] in ("error", "cancelled"):
                if not getattr(ev, "_notified", False):
                    ev._notified = True
        self.after(1200, self._tick_jobs)

    def _on_probe(self, rows):
        # refresh settings window if open
        if hasattr(self, "settings_win") and self.settings_win.winfo_exists():
            self._fill_provider_table(rows)

    # ------------------------------------------------------------- settings
    def open_settings(self):
        w = getattr(self, "settings_win", None)
        if w and w.winfo_exists():
            w.lift()
            return
        w = tk.Toplevel(self)
        self.settings_win = w
        w.title("Providers / Settings")
        w.geometry("880x560")
        w.configure(bg=BG)

        nb = ttk.Notebook(w)
        nb.pack(fill="both", expand=True, padx=8, pady=8)
        tab_cloud = ttk.Frame(nb)
        tab_howto = ttk.Frame(nb)
        nb.add(tab_cloud, text="Providers")
        nb.add(tab_howto, text="How this works")

        cols = ("on", "url", "key", "prio", "state", "detail", "queue")
        tree = ttk.Treeview(tab_cloud, columns=cols, show="headings", height=6)
        heads = {"on": "On", "url": "Tunnel URL (paste from notebook)", "key": "Token",
                 "prio": "Prio", "state": "State", "detail": "Detail", "queue": "Run/Pend"}
        for c in cols:
            tree.heading(c, text=heads[c])
            tree.column(c, width={"url": 320, "detail": 200}.get(c, 60), anchor="w")
        tree.pack(fill="both", expand=True, padx=6, pady=6)
        self._prov_tree = tree
        self._fill_provider_table(self.router.status_table())

        bf = ttk.Frame(tab_cloud)
        bf.pack(fill="x", padx=6, pady=(0, 6))
        ttk.Button(bf, text="Edit selected", command=self._edit_provider).pack(side="left")
        ttk.Button(bf, text="Probe all now", command=lambda: self.router.probe_all(self._on_probe)).pack(side="left", padx=6)
        ttk.Button(bf, text="Failover: max hops", command=lambda: None).pack_forget()
        tk.Label(bf, text="Router tries providers by priority; dead ones cool down and jobs hop to the next.",
                 bg=BG, fg="#8890a4", font=("Segoe UI", 8)).pack(side="left", padx=10)

        txt = tk.Text(tab_howto, bg=BG2, fg=FG, relief="flat", wrap="word",
                      font=("Segoe UI", 10), padx=14, pady=12)
        txt.pack(fill="both", expand=True)
        txt.insert("1.0", HOWTO_TEXT)
        txt.configure(state="disabled")

    def _fill_provider_table(self, rows):
        tree = self._prov_tree
        tree.delete(*tree.get_children())
        for r in rows:
            cfgp = self.cfg.provider(r["id"])
            tree.insert("", "end", iid=r["id"], values=(
                "\u2713" if r["enabled"] else "",
                cfgp.get("base_url", ""),
                "\u2713" if cfgp.get("api_key") else "",
                cfgp.get("priority", ""),
                r["state"], r["detail"], r["queue"]))

    def _edit_provider(self):
        sel = self._prov_tree.selection()
        if not sel:
            return
        pid = sel[0]
        cfgp = self.cfg.provider(pid)
        d = tk.Toplevel(self.settings_win)
        d.title("Provider: " + pid)
        d.configure(bg=BG)
        d.resizable(False, False)
        vars_ = {}
        rows = [("enabled", tk.BooleanVar(value=cfgp.get("enabled", True))),
                ("base_url", tk.StringVar(value=cfgp.get("base_url", ""))),
                ("api_key", tk.StringVar(value=cfgp.get("api_key", ""))),
                ("priority", tk.IntVar(value=cfgp.get("priority", 5)))]
        for i, (k, v) in enumerate(rows):
            tk.Label(d, text=k, bg=BG, fg=FG, width=10, anchor="w").grid(row=i, column=0, sticky="w", padx=8, pady=4)
            if k == "enabled":
                tk.Checkbutton(d, variable=v, bg=BG2, activebackground=BG2).grid(row=i, column=1, sticky="w")
            else:
                tk.Entry(d, textvariable=v, bg=BG2, fg=FG, insertbackground=FG,
                         relief="flat", width=64).grid(row=i, column=1, sticky="we", padx=(0, 8), pady=4)
            vars_[k] = v

        def save():
            cfgp["enabled"] = bool(vars_["enabled"].get())
            cfgp["base_url"] = vars_["base_url"].get().strip().rstrip("/")
            cfgp["api_key"] = vars_["api_key"].get().strip()
            try:
                cfgp["priority"] = int(vars_["priority"].get())
            except ValueError:
                pass
            self.cfg.save()
            d.destroy()
            self.router.probe_all(self._on_probe)
        ttk.Button(d, text="Save & probe", style="Accent.TButton", command=save).grid(
            row=len(rows), column=1, sticky="e", padx=8, pady=8)

    def _on_close(self):
        try:
            self.cfg.save()
            self.preview.stop()
        except Exception:
            pass
        self.destroy()


HOWTO_TEXT = """QWENIFICATION - how the cloud part works (read me once, it's short)

Google Colab / Kaggle / SageMaker notebooks give you a free GPU VM, but they are
NOT reachable from the internet by default, and no app can 'log into your Google'
and boot them for you without OAuth + account glue. So instead of that, we flip it:

  YOU start a notebook ONCE (recipes below), run its cells, and it prints a public
  URL like https://abc123.trycloudflare.com . That URL is a tiny proxy that boots
  ComfyUI inside the notebook and forwards our protocol (/health /upload /prompt
  /history /view). Paste each URL into Providers above. Done.

From then on Qwenification behaves like OpenRouter, except the 'models' are your
own notebook GPUs: every job goes to the lowest-priority-number HEALTHY provider;
if one dies (Colab idle-timeout, Kaggle session end, tunnel churn) the job is
automatically re-submitted to the next one, and the dead one cools down for a bit.
You can keep 1..N notebooks running; more URLs = more resilience.

Setup recipes (notebook files ship in the 'cloud' folder of this repo):
  * colab_proxy.ipynb  -> paste into https://colab.research.google.com , set
    Runtime > T4 GPU, Run all, copy the printed URL into provider 'colab'.
    (Free T4; disconnects after ~90 min idle - fine as a backup node.)
  * comfy_kernel.py    -> upload as a Kaggle Kernel with GPU enabled, attach any
    Stable-Diffusion model dataset from Kaggle Datasets, copy printed URL into
    provider 'kaggle'. (Kaggle gives 30h/week free GPU - most reliable here.)
  * sagemaker_studio.ipynb -> AWS Studio 'ComfyUI' app; port 8188 has a built-in
    proxied URL - paste that directly into provider 'sage', no tunnel needed
    (not free, but rock solid).

Tunnels: the notebooks use cloudflared quick tunnels (no signup) or ngrok
(needs a free auth token) automatically - the notebook prints which one worked.

Tip: the 'local' provider slot takes ANY ComfyUI you own (e.g. your gaming PC at
http://192.168.x.x:8188 running the same proxy or stock ComfyUI behind the
comfy-native shim) - same pool, instant failover target.

Why not literally drive Google's servers? Projects like 'omnirouter'-style
bridges exist for LLM APIs, but Colab/Kaggle forbid automated login/session
spawning in their ToS for always-on serving; the user-run-notebook pattern is
the compliant way to get the same router-over-free-GPUs effect."""
