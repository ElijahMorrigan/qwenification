"""Engine: glues tasks -> workflows -> router, incl. input uploads and native ffmpeg ops."""
import os
import time

from . import tasks as tasks_mod
from .config import app_data_dir


class EngineError(Exception):
    pass


# node classes whose inputs reference uploaded files
_FILE_FIELDS = {
    "LoadImage": "image",
    "VHS_LoadVideo": "video",
}


def get_router(config):
    from ..cloud.router import Router
    return Router(config)


def task_by_id(tid):
    return tasks_mod.task_by_id(tid)


def edit_modes(tid):
    return tasks_mod.EDIT_MODES.get(tid, [])


def checkpoints():
    return tasks_mod.MODELS["checkpoint"]


def video_models():
    return tasks_mod.MODELS["video_model"]


# ------------------------------------------------------------------ submit
def submit_job(router, config, task_id, params):
    """Returns a JobEvent. Native tasks run in a thread too (uniform UI)."""
    if task_id == "videoedit":
        return _submit_native(router, config, task_id, params, _run_videoedit)
    if task_id == "imageedit" and params.get("mode") in ("crop", "resize"):
        return _submit_native(router, config, task_id, params, _run_imageedit_native)
    return _submit_cloud(router, config, task_id, params)


class _NativeJob(object):
    """Duck-typed stand-in for JobEvent so the UI can treat both alike."""

    def __init__(self, task_id, params):
        import threading
        self.task_id = task_id
        self.params = params
        self.status = "running"
        self.provider = "native-ffmpeg"
        self.progress = 0.2
        self.message = "Working locally..."
        self.outputs = []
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


def _submit_native(router, config, task_id, params, fn):
    import threading
    ev = _NativeJob(task_id, params)

    def work():
        try:
            outs = fn(config, params)
            ev.set(status="done", progress=1.0, outputs=outs, message="Done locally")
        except Exception as e:
            ev.set(status="error", error=str(e), message=str(e))
    t = threading.Thread(target=work)
    t.daemon = True
    t.start()
    return ev


def _out_path(config, task_id, src, suffix):
    base = os.path.splitext(os.path.basename(src))[0]
    dest_dir = config.output_dir
    name = "%s_%s_%s_%s" % (time.strftime("%Y%m%d-%H%M%S"), task_id, suffix, base + ".mp4")
    return os.path.join(dest_dir, name)


def _run_videoedit(config, params):
    from ..tools import media
    src = params.get("video")
    mode = params.get("mode")
    if not src or not os.path.exists(src):
        raise EngineError("Pick a video file first.")
    dst = _out_path(config, "videoedit", src, mode)
    if mode == "trim":
        # simple default: keep middle 50%; extend UI later
        info = media.probe(src)
        media.video_trim(src, dst, info["duration"] * 0.25, info["duration"] * 0.75)
    elif mode == "speed":
        media.video_speed(src, dst.replace(".mp4", "_x2.mp4"), 2.0)
        dst = dst.replace(".mp4", "_x2.mp4")
    elif mode == "resize":
        info = media.probe(src)
        media.video_resize(src, dst, max(2, info["w"] // 2), max(2, info["h"] // 2))
    elif mode == "extract_frames":
        dstdir = dst.rsplit(".", 1)[0] + "_frames"
        media.video_extract_frames(src, dstdir, fps=1)
        return [dstdir]
    elif mode == "stabilize":
        media.run_ffmpeg(["-i", src, "-vf",
                          "vidstabdetect=shakiness=5:accuracy=15:result=/tmp/transforms.trf", src])
        media.run_ffmpeg(["-i", src, "-vf",
                          "vidstabtransform=input=/tmp/transforms.trf:smoothing=15,unsharp=5:5:0.8:3:3:0.4", dst])
    elif mode == "concat":
        raise EngineError("Concat: select multiple files via double-shift in the picker (coming soon); "
                          "use trim/speed/resize meanwhile.")
    else:
        raise EngineError("Unknown video edit mode: %s" % mode)
    return [dst]


def _run_imageedit_native(config, params):
    from ..tools import media
    src = params.get("image")
    mode = params.get("mode")
    if not src or not os.path.exists(src):
        raise EngineError("Pick an image first.")
    dst = _out_path(config, "imageedit", src, mode).replace(".mp4", ".png")
    info = media.probe(src)
    w, h = info["w"] or 512, info["h"] or 512
    if mode == "crop":
        media.image_crop(src, dst, w // 8, h // 8, w * 3 // 4, h * 3 // 4)
    else:
        media.image_scale(src, dst, min(w * 2, 4096), min(h * 2, 4096))
    return [dst]


# ------------------------------------------------------------------- cloud
def _submit_cloud(router, config, task_id, params):
    templates = tasks_mod.load_user_templates()

    def builder(provider_id):
        # rebuilt per attempt so each provider gets its own uploaded filenames
        return tasks_mod.build_workflow(task_id, params, templates)

    def uploader(prov, workflow):
        for node in workflow.values():
            ct = node.get("class_type")
            if ct in _FILE_FIELDS:
                field = _FILE_FIELDS[ct]
                lp = params.get(field)
                if lp and os.path.exists(lp):
                    node["inputs"][field] = prov.upload(lp)
        return workflow

    return router.submit(task_id, params, builder, uploader)
