"""Task catalog: the 8 features, each mapped to a ComfyUI workflow template.

Templates use placeholder tokens like {{prompt}}, {{width}} that build_workflow()
substitutes. Files (image/video input) are uploaded to the provider first and
referenced by their returned ComfyUI input filename.
"""
import json
import os
import re

# ---------------------------------------------------------------- model zoo
# Checkpoint names are what you'd see inside ComfyUI's loader. Users can edit
# workflows.json on disk to match whatever they installed in their notebooks.
MODELS = {
    "checkpoint": [
        "sd_xl_base_1.0.safetensors",
        "juggernautXL_v9.safetensors",
        "dreamshaper_8.safetensors",
        "AnimateDiff/mm_sd_v15_v2.ckpt",
    ],
    "video_model": [
        "Wan2.1-T2V-1.3B",
        "Wan2.1-I2V-14B-480P",
        "HunyuanVideo",
        "CogVideoX-5b",
        "ltx-video-2b-v0.9",
    ],
}

TASKS = [
    {"id": "txt2vid",   "name": "Text To Video",   "icon": "\U0001F3AC", "inputs": ["prompt", "model", "size", "duration", "fps", "seed"]},
    {"id": "img2vid",   "name": "Image To Video",  "icon": "\U0001F5BC", "inputs": ["prompt", "image", "model", "duration", "fps", "seed"]},
    {"id": "vid2vid",   "name": "Video To Video",  "icon": "\u2728",     "inputs": ["prompt", "video", "model", "strength", "seed"]},
    {"id": "txt2img",   "name": "Text To Image",   "icon": "\u270D",     "inputs": ["prompt", "negative", "model", "size", "steps", "cfg", "seed"]},
    {"id": "img2img",   "name": "Image To Image",  "icon": "\U0001F58B", "inputs": ["prompt", "negative", "image", "model", "strength", "steps", "seed"]},
    {"id": "videoedit", "name": "Video Editor",    "icon": "\u2702",     "inputs": ["video", "mode"]},
    {"id": "imageedit", "name": "Image Editor",    "icon": "\U0001F9F4", "inputs": ["image", "mode"]},
    {"id": "extend",    "name": "Video Extender",  "icon": "\U0001F4C8", "inputs": ["video", "model", "duration", "seed"]},
]

EDIT_MODES = {
    "videoedit": ["trim", "concat", "resize", "speed", "stabilize", "extract_frames"],
    "imageedit": ["upscale_4x", "crop", "remove_background", "inpaint", "restore_face"],
}


def _w_txt2img():
    return {
        "1": {"class_type": "CheckpointLoaderSimple",
              "inputs": {"ckpt_name": "{{model}}"}},
        "2": {"class_type": "CLIPTextEncode", "inputs": {"text": "{{prompt}}", "clip": ["1", 1]}},
        "3": {"class_type": "CLIPTextEncode", "inputs": {"text": "{{negative}}", "clip": ["1", 1]}},
        "4": {"class_type": "EmptyLatentImage",
              "inputs": {"width": "{{@width}}", "height": "{{@height}}", "batch_size": 1}},
        "5": {"class_type": "KSampler",
              "inputs": {"seed": "{{@seed}}", "steps": "{{@steps}}", "cfg": "{{@cfg}}",
                         "sampler_name": "dpmpp_2m", "scheduler": "karras", "denoise": 1.0,
                         "model": ["1", 0], "positive": ["2", 0], "negative": ["3", 0],
                         "latent_image": ["4", 0]}},
        "6": {"class_type": "VAEDecode", "inputs": {"samples": ["5", 0], "vae": ["1", 2]}},
        "7": {"class_type": "SaveImage", "inputs": {"images": ["6", 0], "filename_prefix": "qwenification/t2i"}},
    }


def _w_img2img():
    wf = _w_txt2img()
    wf["0"] = {"class_type": "LoadImage", "inputs": {"image": "{{image}}"}}
    wf["4"] = {"class_type": "VAEEncode", "inputs": {"pixels": ["0", 0], "vae": ["1", 2]}}
    wf["5"]["inputs"]["denoise"] = "{{@strength}}"
    return wf


def _w_txt2vid():
    # Generic AnimateDiff-style SD1.5 template; replace with Wan/Hunyuan graph in
    # workflows.json once your notebook has those custom nodes installed.
    return {
        "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "{{model}}"}},
        "2": {"class_type": "CLIPTextEncode", "inputs": {"text": "{{prompt}}", "clip": ["1", 1]}},
        "3": {"class_type": "CLIPTextEncode", "inputs": {"text": "", "clip": ["1", 1]}},
        "4": {"class_type": "EmptySD3LatentImage",
              "inputs": {"width": "{{@width}}", "height": "{{@height}}", "batch_size": "{{@frames}}"}},
        "5": {"class_type": "ADE_AnimateDiffLoaderGen1", "inputs": {"model": ["1", 0]}},
        "6": {"class_type": "KSampler",
              "inputs": {"seed": "{{@seed}}", "steps": 20, "cfg": 8.0,
                         "sampler_name": "euler_ancestral", "scheduler": "normal", "denoise": 1.0,
                         "model": ["5", 0], "positive": ["2", 0], "negative": ["3", 0],
                         "latent_image": ["4", 0]}},
        "7": {"class_type": "VAEDecode", "inputs": {"samples": ["6", 0], "vae": ["1", 2]}},
        "8": {"class_type": "VHS_VideoCombine",
              "inputs": {"images": ["7", 0], "frame_rate": "{{@fps}}",
                         "format": "video/h264-mp4", "filename_prefix": "qwenification/t2v"}},
    }


def _w_img2vid():
    wf = _w_txt2vid()
    wf["0"] = {"class_type": "LoadImage", "inputs": {"image": "{{image}}"}}
    wf["4"] = {"class_type": "VAEEncode", "inputs": {"pixels": ["0", 0], "vae": ["1", 2]}}
    return wf


def _w_vid2vid():
    wf = _w_txt2vid()
    wf["0"] = {"class_type": "VHS_LoadVideo", "inputs": {"video": "{{video}}", "custom_width": 512, "custom_height": 512}}
    wf["4"] = {"class_type": "VAEEncode", "inputs": {"pixels": ["0", 0], "vae": ["1", 2]}}
    wf["6"]["inputs"]["denoise"] = "{{@strength}}"
    return wf


def _w_extend():
    # Load video -> take conditioning -> generate `frames` new latents conditioned on
    # prompt, combine with source tail. Simplified single-pass template; override in
    # workflows.json for real Wan/Hunyuan image-to-video-continuation graphs.
    return {
        "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "{{model}}"}},
        "2": {"class_type": "CLIPTextEncode", "inputs": {"text": "{{prompt}}", "clip": ["1", 1]}},
        "3": {"class_type": "CLIPTextEncode", "inputs": {"text": "", "clip": ["1", 1]}},
        "0": {"class_type": "VHS_LoadVideo", "inputs": {"video": "{{video}}", "custom_width": "{{@width}}", "custom_height": "{{@height}}"}},
        "4": {"class_type": "VAEEncode", "inputs": {"pixels": ["0", 0], "vae": ["1", 2]}},
        "6": {"class_type": "KSampler",
              "inputs": {"seed": "{{@seed}}", "steps": 20, "cfg": 8.0,
                         "sampler_name": "euler_ancestral", "scheduler": "normal", "denoise": 0.85,
                         "model": ["1", 0], "positive": ["2", 0], "negative": ["3", 0],
                         "latent_image": ["4", 0]}},
        "7": {"class_type": "VAEDecode", "inputs": {"samples": ["6", 0], "vae": ["1", 2]}},
        "8": {"class_type": "VHS_VideoCombine",
              "inputs": {"images": ["7", 0], "frame_rate": "{{@fps}}",
                         "format": "video/h264-mp4", "filename_prefix": "qwenification/extend"}},
    }


_TEMPLATES = {
    "txt2img": _w_txt2img,
    "img2img": _w_img2img,
    "txt2vid": _w_txt2vid,
    "img2vid": _w_img2vid,
    "vid2vid": _w_vid2vid,
    "extend": _w_extend,
}

# Native (no GPU) operations handled locally by ffmpeg — no provider needed.
NATIVE_VIDEOEDIT = True
NATIVE_IMAGEEDIT = False  # upscale/inpaint still need the cloud; crop is native in ui


def task_by_id(tid):
    for t in TASKS:
        if t["id"] == tid:
            return t
    raise KeyError(tid)


_TOKEN_RE = re.compile(r"\{\{(\w+)\}\}")


def build_workflow(task_id, params, user_templates=None):
    """Fill a workflow template with params. user_templates (from workflows.json)
    can override the built-in graph for any task."""
    templates = {k: v() for k, v in _TEMPLATES.items()}
    if user_templates:
        for k, v in user_templates.items():
            templates[k] = v
    if task_id not in templates:
        raise ValueError("task %s is not a comfy workflow task" % task_id)
    defaults = {
        "prompt": "", "negative": "", "model": MODELS["checkpoint"][0],
        "width": 1024, "height": 1024, "steps": 25, "cfg": 7.0,
        "seed": 0, "strength": 0.65, "fps": 12, "frames": 16,
        "image": "", "video": "",
    }
    defaults.update(params or {})
    # UI passes WxH via a single "size" param
    size = defaults.pop("size", None)
    if isinstance(size, str) and "x" in size.lower():
        w, h = size.lower().split("x", 1)
        defaults["width"], defaults["height"] = int(w), int(h)
    if "duration" in defaults and "fps" in defaults:
        try:
            defaults["frames"] = int(float(defaults["duration"]) * int(defaults["fps"]))
        except (TypeError, ValueError):
            pass
    if not defaults.get("model"):
        defaults["model"] = MODELS["checkpoint"][0]

    def walk(node):
        """Fill placeholder tokens in-structure so JSON types survive and
        free-text values (prompts!) are never re-parsed as JSON."""
        if isinstance(node, dict):
            return {k: walk(v) for k, v in node.items()}
        if isinstance(node, list):
            return [walk(v) for v in node]
        if isinstance(node, str) and node.startswith("{{") and node.endswith("}}"):
            typed = node.startswith("{{@")
            key = node[(3 if typed else 2):-2]
            if key not in defaults:
                raise ValueError("missing value for %s" % node)
            v = defaults[key]
            if not typed:
                return str(v)
            try:
                f = float(v)
            except (TypeError, ValueError):
                return 0
            # tokens that must stay floats vs ints
            if key in ("cfg", "strength", "denoise") or "." in str(v):
                return f
            return int(f)
        return node

    wf = json.loads(json.dumps(templates[task_id]))  # deep copy
    return walk(wf)


def user_templates_path():
    from .config import app_data_dir
    return os.path.join(app_data_dir(), "workflows.json")


def load_user_templates():
    p = user_templates_path()
    try:
        with open(p, "r", encoding="utf-8") as f:
            return json.load(f)
    except (IOError, OSError, ValueError):
        return None
