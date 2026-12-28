"""Build and inspect a small, offline subset of ComfyUI API prompt graphs."""
from __future__ import annotations

from collections import Counter
from graphlib import CycleError, TopologicalSorter
import hashlib
from itertools import product
from math import prod
import re
from typing import NamedTuple

from aiwb.base import WorkError, encode, input_schema, load, simple_name, suspicious, validate

__all__ = ["SPECS", "run"]

_MAX_BYTES = 128 * 1024
_MAX_VARIANTS = 32
_MAX_SEED = 2**53 - 1
_SIZE = {"type": "integer", "minimum": 64, "maximum": 2048, "default": 512,
         "description": "像素，8 的倍数。图生图时按目标比例居中裁切。"}
_TEXT = {"type": "string", "maxLength": 2048}
_POSITIVE = {**_TEXT, "minLength": 1, "description": "正向画面描述。请先移除敏感信息。"}
_CHECKPOINT = {"type": "string", "minLength": 1, "maxLength": 120,
               "description": "已获准使用的本地 .safetensors 检查点文件名。仅作引用。"}
_REFERENCE = {"type": "string", "minLength": 1, "maxLength": 120,
              "description": "图生图使用的 ComfyUI 输入图像文件名。PNG/JPEG/WebP，仅读取名称。"}
_SRC = {"type": "string", "format": "file",
        "description": "工作区内的 API prompt 图，UTF-8 .json，最大 128 KiB。"}
_SAMPLING = {
    "seed": {"type": "integer", "minimum": 0, "maximum": _MAX_SEED, "default": 42},
    "steps": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20},
    "cfg": {"type": "number", "minimum": 0, "maximum": 30, "default": 7},
    "sampler_name": {"type": "string", "enum": ["euler", "euler_ancestral", "heun", "dpmpp_2m"],
                     "default": "euler"},
    "scheduler": {"type": "string", "enum": ["normal", "karras", "simple", "exponential"],
                  "default": "normal"},
    "denoise": {"type": "number", "minimum": 0.1, "maximum": 1,
                "description": "文生图固定为 1，图生图默认 0.55 且必须小于 1。"},
}
_AXES = {"positive": _POSITIVE, **_SAMPLING}
_GRID = {"type": "object", "additionalProperties": False,
         "properties": {k: {"type": "array", "minItems": 1, "maxItems": _MAX_VARIANTS,
                            "items": {a: b for a, b in spec.items() if a != "default"}}
                        for k, spec in _AXES.items()},
         "description": "按各轴的候选值交叉组合，共 2–32 组。每个轴的值须唯一。"}
_ENGINE = "ComfyUI API JSON · Python stdlib · offline"
_EXAMPLE = "examples/comfy/txt2img.api.json"
SPECS = {
    "comfy.build": {
        "summary": "离线编写文生图或图生图工作流 / ComfyUI txt2img and img2img API graph",
        "engine": _ENGINE, "tags": ["ComfyUI", "AI绘画", "扩散模型", "生成图片", "分镜", "Stable Diffusion"],
        "inputs": {"checkpoint": _CHECKPOINT, "positive": _POSITIVE, "negative": {**_TEXT, "default": ""},
                   "reference": _REFERENCE, "width": _SIZE, "height": _SIZE, **_SAMPLING},
        "required": ["checkpoint", "positive"], "requires": [],
        "outputs": ["graph", "sha256", "summary", "rendered"],
        "example": {"checkpoint": "approved.safetensors",
                    "positive": "small brass observatory above a sea of clouds, indigo ink"},
    },
    "comfy.validate": {
        "summary": "离线检查内置节点、连线、参数和环路 / validate ComfyUI API graph",
        "engine": _ENGINE, "tags": ["工作流校验", "白名单", "连线类型", "DAG", "ComfyUI"],
        "inputs": {"src": _SRC}, "required": ["src"], "requires": [],
        "outputs": ["valid", "issue", "sha256", "summary", "rendered"],
        "example": {"src": _EXAMPLE},
    },
    "comfy.variants": {
        "summary": "批量编排种子、分镜提示和参数对照 / ComfyUI seed sweep and parameter grid",
        "engine": _ENGINE, "tags": ["种子", "分镜", "动画关键帧", "批量", "参数对比", "CFG", "ComfyUI"],
        "inputs": {"src": _SRC, "grid": _GRID,
                   "seed_count": {"type": "integer", "minimum": 1, "maximum": _MAX_VARIANTS,
                                  "default": 1, "description": "从原种子起连续取值。大于 1 时不要传 grid.seed。"}},
        "required": ["src"], "requires": [],
        "outputs": ["graphs", "manifest", "count", "review", "rendered"],
        "example": {"src": _EXAMPLE, "seed_count": 2, "grid": {"steps": [16, 24], "cfg": [5, 7]}},
    },
    "comfy.compare": {
        "summary": "按实际连接比较两份工作流的生成参数 / compare ComfyUI graph settings",
        "engine": _ENGINE, "tags": ["ComfyUI", "参数差异", "工作流对比", "diff", "复现"],
        "inputs": {"before": _SRC, "after": _SRC}, "required": ["before", "after"], "requires": [],
        "outputs": ["equal", "differences", "before_sha256", "after_sha256", "rendered"],
        "example": {"before": _EXAMPLE, "after": "examples/comfy/img2img.api.json"},
    },
}

# Each stock class declares ordered outputs and an exact input schema.
# A string denotes a required connection. A dict denotes a literal value.
_NODES = {
    "CheckpointLoaderSimple": (("MODEL", "CLIP", "VAE"), {"ckpt_name": _CHECKPOINT}),
    "EmptyLatentImage": (("LATENT",), {"width": _SIZE, "height": _SIZE,
                                      "batch_size": {"type": "integer", "enum": [1]}}),
    "CLIPTextEncode": (("CONDITIONING",), {"text": _TEXT, "clip": "CLIP"}),
    "KSampler": (("LATENT",), {"model": "MODEL", "positive": "CONDITIONING", "negative": "CONDITIONING",
                              "latent_image": "LATENT", **_SAMPLING}),
    "LoadImage": (("IMAGE", "MASK"), {"image": _REFERENCE}),
    "ImageScale": (("IMAGE",), {"image": "IMAGE", "width": _SIZE, "height": _SIZE,
                               "upscale_method": {"type": "string", "enum": ["lanczos", "bicubic", "bilinear",
                                                                            "area", "nearest-exact"]},
                               "crop": {"type": "string", "enum": ["center", "disabled"]}}),
    "VAEEncode": (("LATENT",), {"pixels": "IMAGE", "vae": "VAE"}),
    "VAEDecode": (("IMAGE",), {"samples": "LATENT", "vae": "VAE"}),
    "SaveImage": ((), {"images": "IMAGE", "filename_prefix": {"type": "string", "maxLength": 80}}),
}
_COMMON = {"CheckpointLoaderSimple": 1, "CLIPTextEncode": 2, "KSampler": 1, "VAEDecode": 1, "SaveImage": 1}
_PRIVATE = {"positive", "negative", "checkpoint", "reference"}


class _Invalid(ValueError):
    def __init__(self, code, node="", field=""):
        self.issue = {"code": code, "node": node, "input": field}
        super().__init__(f"ComfyUI 图检查失败。{code} {node} {field}".strip())


class _Plan(NamedTuple):
    settings: dict
    sampler: str
    positive: str
    save: str

    def summary(self):
        return {k: v for k, v in self.settings.items() if k not in _PRIVATE}


def _safe_text(s):
    # Catch quoted JSON credentials as well as key=value forms.
    plain = s.replace('"', "").replace("'", "")
    return (all(c.isprintable() or c in "\t\n\r" for c in s)
            and not suspicious(plain) and not re.search(r"(?i)\b(?:embedding|lora|lyco)\s*:", s))


def _literal(node, field, value, schema):
    try:
        validate(value, schema)
        if field in ("width", "height") and value % 8:
            raise ValueError
        if isinstance(value, str) and not _safe_text(value):
            raise ValueError
        if field in ("ckpt_name", "image", "filename_prefix"):
            if (not simple_name(value) or ".." in value or len(value.encode()) > 180
                    or not re.fullmatch(r"[A-Za-z0-9_\u3400-\u9fff][A-Za-z0-9_. \u3400-\u9fff-]*", value)
                    or re.match(r"(?i)(?:con|prn|aux|nul|com[0-9]|lpt[0-9]) *(?:\.|$)", value)):
                raise ValueError
            if field == "ckpt_name" and not value.lower().endswith(".safetensors"):
                raise ValueError
            if field == "image" and not value.lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
                raise ValueError
    except (ValueError, WorkError):
        raise _Invalid("invalid_value", node, field) from None


def _inspect(graph):
    if type(graph) is not dict or not 1 <= len(graph) <= 9:
        raise _Invalid("graph_size")
    kinds, deps, links = {}, {}, []
    for node, item in graph.items():
        if not re.fullmatch(r"[0-9]{1,9}", node):
            raise _Invalid("node_id")
        if (type(item) is not dict or not {"class_type", "inputs"} <= item.keys()
                or item.keys() - {"class_type", "inputs", "_meta"}):
            raise _Invalid("node_fields", node)
        if "_meta" in item:
            meta = item["_meta"]
            if (type(meta) is not dict or meta.keys() != {"title"} or type(meta["title"]) is not str
                    or len(meta["title"]) > 160 or not _safe_text(meta["title"])):
                raise _Invalid("metadata", node)
        kind, inputs = item["class_type"], item["inputs"]
        if type(kind) is not str or kind not in _NODES:
            raise _Invalid("unsupported_node", node)
        kinds[node], deps[node] = kind, set()
        fields = _NODES[kind][1]
        if type(inputs) is not dict or inputs.keys() != fields.keys():
            raise _Invalid("input_fields", node)
        for field, rule in fields.items():
            value = inputs[field]
            if isinstance(rule, dict):
                _literal(node, field, value, rule)
                continue
            if (type(value) is not list or len(value) != 2 or type(value[0]) is not str
                    or type(value[1]) is not int or value[1] < 0):
                raise _Invalid("invalid_link", node, field)
            if value[0] not in graph:
                raise _Invalid("missing_node", node, field)
            deps[node].add(value[0])
            links.append((node, field, rule, *value))
    try:
        order = list(TopologicalSorter(deps).static_order())
    except CycleError:
        raise _Invalid("cycle") from None
    for node, field, expected, source, slot in links:
        outputs = _NODES[kinds[source]][0]
        if slot >= len(outputs):
            raise _Invalid("port_index", node, field)
        if outputs[slot] != expected:
            raise _Invalid("port_type", node, field)

    img = "LoadImage" in kinds.values()
    shape = {"LoadImage": 1, "VAEEncode": 1} if img else {"EmptyLatentImage": 1}
    if img and "ImageScale" in kinds.values():
        shape["ImageScale"] = 1
    if Counter(kinds.values()) != {**_COMMON, **shape}:
        raise _Invalid("profile")
    ids = {kind: node for node, kind in kinds.items()}
    save, sampler = ids["SaveImage"], ids["KSampler"]
    used = {save}
    for node in reversed(order):
        if node in used:
            used.update(deps[node])
    if len(used) != len(graph):
        raise _Invalid("disconnected")
    if deps[save] != {ids["VAEDecode"]}:
        raise _Invalid("profile")
    inputs = {node: item["inputs"] for node, item in graph.items()}
    sample = inputs[sampler]
    positive = sample["positive"][0]
    if not inputs[positive]["text"].strip():
        raise _Invalid("empty_positive", positive, "text")
    if (sample["denoise"] < 1) != img:
        raise _Invalid("mode_denoise", sampler, "denoise")
    size = inputs.get(ids.get("ImageScale" if img else "EmptyLatentImage"), {})
    settings = {
        "mode": "img2img" if img else "txt2img", "width": size.get("width", "input"),
        "height": size.get("height", "input"), "crop": size.get("crop", ""),
        "upscale_method": size.get("upscale_method", ""),
        "checkpoint": inputs[ids["CheckpointLoaderSimple"]]["ckpt_name"],
        "reference": inputs[ids["LoadImage"]]["image"] if img else "",
        "positive": inputs[positive]["text"], "negative": inputs[sample["negative"][0]]["text"],
        **{k: sample[k] for k in _SAMPLING},
    }
    return _Plan(settings, sampler, positive, save)


def _build(p):
    def node(kind, **inputs):
        return {"class_type": kind, "inputs": inputs}

    img = "reference" in p
    sample = {k: p[k] for k in _SAMPLING if k in p}
    sample.setdefault("denoise", 0.55 if img else 1)
    size = {"width": p["width"], "height": p["height"]}
    graph = {
        "3": node("KSampler", model=["4", 0], positive=["6", 0], negative=["7", 0],
                  latent_image=["5", 0], **sample),
        "4": node("CheckpointLoaderSimple", ckpt_name=p["checkpoint"]),
        "5": (node("VAEEncode", pixels=["11", 0], vae=["4", 2]) if img
              else node("EmptyLatentImage", batch_size=1, **size)),
        "6": node("CLIPTextEncode", text=p["positive"], clip=["4", 1]),
        "7": node("CLIPTextEncode", text=p["negative"], clip=["4", 1]),
        "8": node("VAEDecode", samples=["3", 0], vae=["4", 2]),
        "9": node("SaveImage", images=["8", 0], filename_prefix="AIWB"),
    }
    if img:
        graph["10"] = node("LoadImage", image=p["reference"])
        graph["11"] = node("ImageScale", image=["10", 0], crop="center", upscale_method="lanczos", **size)
    return graph


def _write(path, data):
    raw = (encode(data, pretty=True) + "\n").encode()
    path.write_bytes(raw)
    return hashlib.sha256(raw).hexdigest()


def _read(ctx, src):
    path = ctx.file(src)
    if path.suffix.lower() != ".json":
        raise ValueError("仅支持工作区内的 .json 文件。")
    with path.open("rb") as stream:
        raw = stream.read(_MAX_BYTES + 1)
    if len(raw) > _MAX_BYTES:
        raise _Invalid("file_size")
    try:
        graph = load(raw)
    except WorkError:
        raise _Invalid("invalid_json") from None
    return graph, _inspect(graph), hashlib.sha256(raw).hexdigest()


def _variants(ctx, p):
    graph, plan, source_hash = _read(ctx, p["src"])
    grid, n = dict(p.get("grid", {})), p["seed_count"]
    start = plan.settings["seed"]
    if n > 1:
        if "seed" in grid or start + n - 1 > _MAX_SEED:
            raise ValueError("连续种子不可越界或与 grid.seed 同时使用。")
        grid["seed"] = list(range(start, start + n))
    if (not 2 <= prod(map(len, grid.values())) <= _MAX_VARIANTS
            or any(len(set(values)) != len(values) for values in grid.values())):
        raise ValueError("请提供 2–32 组参数组合，各轴不允许重复值。")
    axes = {k: grid[k] for k in _AXES if k in grid}
    review_axes = dict(axes)
    if "positive" in axes:
        review_axes["positive"] = list(range(1, len(axes["positive"]) + 1))
    planned = []
    for index, values in enumerate(product(*axes.values()), 1):
        # Only these node inputs are changed. Connections and metadata stay read-only.
        item = graph.copy()
        for node in (plan.sampler, plan.positive, plan.save):
            original = graph[node]
            item[node] = {**original, "inputs": original["inputs"].copy()}
        params = dict(zip(axes, values))
        if "positive" in params:
            item[plan.positive]["inputs"]["text"] = params.pop("positive")
        item[plan.sampler]["inputs"].update(params)
        prefix = f"AIWB_{index:03d}"
        item[plan.save]["inputs"]["filename_prefix"] = prefix
        settings = _inspect(item).settings
        row = {"file": f"prompt-{index:03d}.json", "prefix": prefix,
               "changes": [k for k in axes if settings[k] != plan.settings[k]],
               **{k: settings[k] for k in _SAMPLING}}
        if "positive" in axes:
            row["positive_index"] = axes["positive"].index(settings["positive"]) + 1
        planned.append((item, row))

    # Check all combinations before creating even the first file.
    paths, rows = [], []
    for item, row in planned:
        path = ctx.out(row["file"])
        row["sha256"] = _write(path, item)
        rows.append(row)
        paths.append(str(path))
    review = {"rendered": False, "count": len(rows), "base": plan.summary(), "axes": review_axes}
    manifest = ctx.out("manifest.json")
    _write(manifest, {**review, "source_sha256": source_hash, "variants": rows})
    return {"graphs": paths, "count": len(rows), "review": encode(review),
            "manifest": str(manifest), "rendered": False}


def run(op: str, p: dict, ctx) -> dict:
    if op not in SPECS or type(p) is not dict:
        raise ValueError("未知的 ComfyUI 操作或参数。")
    spec = SPECS[op]
    args = {k: v["default"] for k, v in spec["inputs"].items() if "default" in v}
    args.update(p)
    try:
        validate(args, input_schema(spec))
        encode(args).encode()
    except (WorkError, ValueError):
        raise ValueError("请按 describe 核对参数类型、范围与字符。") from None
    if op == "comfy.build":
        graph = _build(args)
        plan = _inspect(graph)
        path = ctx.out("prompt.json")
        return {"graph": str(path), "sha256": _write(path, graph),
                "summary": plan.summary(), "rendered": False}
    if op == "comfy.validate":
        try:
            _, plan, sha = _read(ctx, args["src"])
        except _Invalid as error:
            return {"valid": False, "issue": error.issue, "summary": {}, "sha256": "", "rendered": False}
        return {"valid": True, "issue": {}, "summary": plan.summary(), "sha256": sha, "rendered": False}
    if op == "comfy.variants":
        return _variants(ctx, args)
    _, before, left = _read(ctx, args["before"])
    _, after, right = _read(ctx, args["after"])
    changes = []
    for k, a in before.settings.items():
        b = after.settings[k]
        if a != b:
            change = {"redacted": True} if k in _PRIVATE else {"before": a, "after": b}
            changes.append({"field": k, **change})
    return {"equal": not changes, "differences": changes, "before_sha256": left,
            "after_sha256": right, "rendered": False}
