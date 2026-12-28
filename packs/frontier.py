"""Offline photographic experiments, independent of any external weights or datasets."""
from __future__ import annotations

import json
import math

__all__ = ["SPECS", "run"]

_SRC = {"type": "string", "format": "file",
        "description": "静态、不透明的 8 位 PNG/JPEG/WebP，单边 8–8192，最多 850 万像素"}
_DEPS = ["py:PIL", "py:numpy"]
_TILE = 65536
_BLIND = "frontier.blind_denoise"
_PEER = "frontier.peer_repair"
_LIGHT = "frontier.relight"
_BENCH = "frontier.benchmark"

SPECS = {
    _BLIND: {
        "summary": "单图自监督降噪与高偏差像素保护 / self-supervised blind-spot denoising",
        "engine": "NumPy ridge regression + Pillow", "requires": _DEPS,
        "tags": ["科研", "图像", "自监督", "高斯噪声", "盲点", "Noise2Self", "Nature Astronomy"],
        "inputs": {
            "src": _SRC,
            "strength": {"type": "number", "minimum": 0, "maximum": 1, "default": 0.85,
                         "description": "预测混合比例，0 保持原图"},
            "max_delta": {"type": "integer", "minimum": 0, "maximum": 255, "default": 80,
                          "description": "任一通道的预测偏差超过此值时保留原像素，255 关闭保护"},
        },
        "required": ["src"], "outputs": ["image", "model", "width", "height", "stats"],
        "example": {"src": "noisy.png", "strength": 0.85, "max_delta": 80},
    },
    _PEER: {
        "summary": "孤立彩色噪点修复与改动蒙版 / peer-based impulse noise repair",
        "engine": "NumPy + Pillow", "requires": _DEPS,
        "tags": ["科研", "图像", "椒盐", "坏点", "脉冲噪声", "修图", "Scientific Reports"],
        "inputs": {
            "src": _SRC,
            "tolerance": {"type": "integer", "minimum": 1, "maximum": 128, "default": 36,
                          "description": "RGB 最大通道差阈值，越大越容易保留原像素"},
        },
        "required": ["src"], "outputs": ["image", "mask", "width", "height", "stats"],
        "example": {"src": "speckles.png", "tolerance": 36},
    },
    _LIGHT: {
        "summary": "局部照明估计与低光校正 / Retinex-inspired uneven illumination correction",
        "engine": "NumPy + Pillow", "requires": _DEPS,
        "tags": ["科研", "图像", "暗部", "低照度", "亮度", "Retinex", "Scientific Reports"],
        "inputs": {
            "src": _SRC,
            "radius": {"type": "integer", "minimum": 2, "maximum": 128, "default": 16,
                       "description": "局部亮度估计半径，单位像素"},
            "strength": {"type": "number", "minimum": 0, "maximum": 1, "default": 0.8,
                         "description": "局部增益的指数，0 保持原图"},
            "max_gain": {"type": "number", "minimum": 1, "maximum": 6, "default": 3.5,
                         "description": "最大增益倍数，用于限制噪声放大"},
        },
        "required": ["src"], "outputs": ["image", "illumination", "width", "height", "stats"],
        "example": {"src": "dim.png", "max_gain": 3},
    },
    _BENCH: {
        "summary": "可复现图像实验，含基线、压力样例与对照图 / reproducible restoration benchmark",
        "engine": "NumPy + Pillow", "requires": _DEPS,
        "tags": ["科研", "论文", "合成实验", "基线", "PSNR", "MAE", "benchmark"],
        "inputs": {
            "seed": {"type": "integer", "minimum": 0, "maximum": 4294967295, "default": 20261215},
            "src": {**_SRC, "description": "可选的清晰参考图。提供后只测试此图，长边缩至最多 384 像素"},
        },
        "required": [], "outputs": ["report", "preview", "summary", "reference", "noisy", "speckles", "dim"],
        "example": {"seed": 20261215},
    },
}


def _params(op, values):
    if op not in SPECS:
        raise ValueError("Unknown frontier operation")
    fields = SPECS[op]["inputs"]
    if values.keys() - fields.keys() or not set(SPECS[op]["required"]) <= values.keys():
        raise ValueError("Invalid or missing frontier parameter")
    params = {}
    for key, field in fields.items():
        if key == "src":
            continue
        value = values.get(key, field["default"])
        types = (int,) if field["type"] == "integer" else (int, float)
        if type(value) not in types or not field["minimum"] <= value <= field["maximum"]:
            raise ValueError("Invalid parameter: " + key)
        params[key] = value
    return params


def _read_image(path, thumbnail=False):
    import numpy as np
    from PIL import Image, ImageOps

    if path.stat().st_size > 48 * 1024 * 1024:
        raise ValueError("Image file must be at most 48 MiB")
    try:
        with Image.open(path, formats=["PNG", "JPEG", "WEBP"]) as image:
            if (min(image.size) < 8 or max(image.size) > 8192
                    or image.width * image.height > 8_500_000):
                raise ValueError("Expected 8–8192 px per side and at most 8.5 MP")
            if getattr(image, "is_animated", False) or image.mode not in ("RGB", "L", "P", "RGBA", "LA"):
                raise ValueError("Expected a static 8-bit RGB or grayscale image")
            # Pillow may silently decode a 16-bit color PNG as RGB8.
            if image.format == "PNG":
                with path.open("rb") as header:
                    header.seek(24)
                    if header.read(1) == b"\x10":
                        raise ValueError("16-bit PNG is not supported")
            rgb = ImageOps.exif_transpose(image)
            if "A" in rgb.getbands() or "transparency" in rgb.info:
                if rgb.convert("RGBA").getchannel("A").getextrema()[0] < 255:
                    raise ValueError("Flatten transparent images onto a chosen background first")
            rgb = rgb.convert("RGB")
            if thumbnail and max(rgb.size) > 384:
                rgb.thumbnail((384, 384), Image.Resampling.LANCZOS)
                if min(rgb.size) < 8:
                    raise ValueError("Benchmark reference is too narrow after resizing")
            return np.array(rgb)
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError("Cannot decode static PNG, JPEG or WebP") from exc


def _u8(array):
    import numpy as np
    return np.clip(np.rint(array), 0, 255).astype(np.uint8)


def _groups(y, x):
    # Blocks of two alternate train/test within each of four parity classes.
    return (y % 2) * 4 + (x % 2) * 2 + (y // 2 + x // 2) % 2


def _features(padded, y, x):
    """No offset is even on both axes. Reflection preserves this property."""
    import numpy as np

    def sample(dy, dx):
        return padded[y + 2 + dy, x + 2 + dx].astype(np.float32)

    pairs = [(sample(dy, dx), sample(-dy, -dx)) for dy, dx in ((0, 1), (1, 0), (1, 1), (1, -1))]
    means = [(a + b) * 0.5 for a, b in pairs]
    base = (means[0] + means[1]) * 0.5
    diagonal = (means[2] + means[3]) * 0.5
    distant = sum(sample(dy, dx) for dy, dx in (
        (-2, -1), (-2, 1), (2, -1), (2, 1), (-1, -2), (-1, 2), (1, -2), (1, 2)
    )) * 0.125
    steep = np.zeros_like(base)
    weight = np.zeros_like(base[:, :1])
    for (a, b), mean in zip(pairs, means):
        # Give more weight to directions with mutually consistent endpoints.
        w = 1.0 / (1.0 + np.mean((a - b) ** 2, axis=1, keepdims=True) / 900.0) ** 2
        steep += w * mean
        weight += w
    aligned = steep / weight
    spread = np.mean((means[0] - means[1]) ** 2, axis=1, keepdims=True)
    flat = 1.0 / (1.0 + spread / 225.0)
    # Regress differences from a constant-preserving reference.
    return base, np.stack((diagonal - base, distant - base, aligned - base,
                           flat * (distant - base), means[0] - means[1]), axis=2)


def _blind(image, strength, max_delta):
    import numpy as np

    height, width = image.shape[:2]
    size = height * width
    padded = np.pad(image, ((2, 2), (2, 2), (0, 0)), mode="reflect")
    full_frame = size <= _TILE
    indices = (np.arange(size) if full_frame else
               np.random.default_rng(0).choice(size, size=_TILE, replace=False))
    y, x = np.divmod(indices, width)
    labels = _groups(y, x)
    base, features = _features(padded, y, x)
    target = image[y, x].astype(np.float32) - base
    weights = np.zeros((8, features.shape[-1]), np.float64)
    counts = []
    for group in range(8):
        # Train on the opposite fold of this parity class. Its feature pixels
        # belong to other classes, so held-out targets cannot enter the fit.
        select = labels == (group ^ 1)
        design = features[select].reshape(-1, weights.shape[1]).astype(np.float64)
        response = target[select].ravel().astype(np.float64)
        counts.append(len(response) // 3)
        if len(response):
            gram = design.T @ design + 4 * len(response) * np.eye(weights.shape[1])
            weights[group] = np.linalg.solve(gram, design.T @ response)
    model = {"kind": "cross_fitted_ridge_v1", "weights": weights.tolist(),
             "features": ["diagonal", "distant", "aligned", "flat_distant", "horizontal_vertical"],
             "train_counts": counts, "sample_seed": 0, "ridge": 4}
    del target
    # When training used every pixel in raster order, its features already
    # match the only prediction tile. Random samples cannot be reused this way.
    if not full_frame:
        del features, base
    dest = np.empty_like(image).reshape(-1, 3)
    restored = 0
    for start in range(0, size, _TILE):
        if not full_frame:
            y, x = np.divmod(np.arange(start, min(size, start + _TILE)), width)
            labels = _groups(y, x)
            base, features = _features(padded, y, x)
        pred = base + np.einsum("ncf,nf->nc", features, weights[labels])
        source = image[y, x].astype(np.float32)
        diff = np.clip(pred, 0, 255) - source
        discard = np.max(np.abs(diff), axis=1) > max_delta
        restored += int(discard.sum())
        diff[discard] = 0
        dest[start:start + _TILE] = _u8(source + strength * diff)
    return dest.reshape(image.shape), model, {"restored_pixels": restored, "training_pixels": len(indices)}


def _peer(image, tolerance):
    """Filter only isolated colors with a locally supported replacement."""
    import numpy as np

    height, width = image.shape[:2]
    size = height * width
    dest = image.copy().reshape(-1, 3)
    dy = np.array([-1, -1, -1, 0, 0, 1, 1, 1])[:, None]
    dx = np.array([-1, 0, 1, -1, 1, -1, 0, 1])[:, None]
    for start in range(0, size, _TILE):
        y, x = np.divmod(np.arange(start, min(size, start + _TILE)), width)
        ny, nx = y + dy, x + dx
        valid = (ny >= 0) & (ny < height) & (nx >= 0) & (nx < width)
        neighbors = image[ny.clip(0, height - 1), nx.clip(0, width - 1)].astype(np.int16)
        center = image[y, x].astype(np.int16)
        peers = (np.abs(neighbors - center).max(axis=2) <= tolerance) & valid
        # At a line endpoint one matching neighbor can still support a feature.
        suspect = peers.sum(axis=0) < np.where(valid.sum(axis=0) < 8, 1, 2)
        if not suspect.any():
            continue
        values = neighbors[:, suspect]
        good = valid[:, suspect]
        columns = np.arange(values.shape[1])
        middle = np.sort(np.where(good[..., None], values, 256), axis=0)[good.sum(axis=0) // 2, columns]
        distances = np.abs(values - middle).sum(axis=2)
        anchor = values[np.argmin(np.where(good, distances, 1024), axis=0), columns]
        agrees = (np.abs(values - anchor).max(axis=2) <= tolerance) & good
        count = agrees.sum(axis=0)
        replacement = (values * agrees[..., None]).sum(axis=0) / count[:, None]
        use = (count >= 3) & (np.abs(replacement - center[suspect]).max(axis=1) > tolerance)
        dest[start + np.flatnonzero(suspect)[use]] = _u8(replacement[use])
    output = dest.reshape(image.shape)
    return output, np.any(output != image, axis=2).astype(np.uint8) * 255, {}


def _relight(image, radius, strength, max_gain):
    import numpy as np
    from PIL import Image, ImageFilter

    def smooth(values, size):
        return np.array(Image.fromarray(values).filter(ImageFilter.BoxBlur(size)), dtype=np.float32)

    peak = image.max(axis=2)
    mean = smooth(peak, radius)
    deviation = smooth(_u8(np.abs(peak - mean)), radius)
    # Approximate the local bright envelope and keep the brightest channel safe.
    envelope = mean + 1.6 * deviation
    wide = smooth(_u8(envelope), 2 * radius)
    illumination = np.maximum(peak, 0.72 * envelope + 0.28 * wide).clip(1, 255)
    gain = np.clip((220.0 / illumination) ** strength, 1, max_gain)
    dest = np.empty_like(image)
    for channel in range(3):
        dest[..., channel] = _u8(image[..., channel] * gain)
    return dest, _u8(illumination), {"mean_gain": round(float(gain.mean()), 5),
                                     "peak_gain": round(float(gain.max()), 5)}


def _restore(op, image, settings):
    if op == _BLIND:
        return _blind(image, **settings)
    if op == _PEER:
        return _peer(image, **settings)
    return _relight(image, **settings)


def _save_json(path, obj):
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
                    encoding="utf-8", newline="\n")
    return str(path)


_TRIALS = {
    _BLIND: ("noisy", "Gaussian sigma", (12, 24), "3x3 binomial blur"),
    _PEER: ("speckles", "impulse probability", (0.03, 0.10), "3x3 channel median"),
    _LIGHT: ("dim", "minimum intensity multiplier", (0.32, 0.16), "global peak gamma 0.55"),
}
_REFERENCES = {
    _BLIND: ["https://doi.org/10.1038/s41550-025-02484-z",
             "https://proceedings.mlr.press/v97/batson19a.html"],
    _PEER: ["https://doi.org/10.1038/s41598-026-46589-5"],
    _LIGHT: ["https://doi.org/10.1038/s41598-026-64604-7"],
}


def _scenes(rng):
    """Deterministic geometry, several spatial scales and one adverse texture."""
    import numpy as np
    from PIL import Image, ImageDraw

    h, w = 144, 224
    y, x = np.mgrid[:h, :w]
    # Flat sky, sharp silhouettes, horizontal edges and sparse bright windows.
    ramp = (y / h)[..., None]
    harbor = Image.fromarray(_u8([58, 115, 150] + ramp * [200, 97, -26]))
    draw = ImageDraw.Draw(harbor)
    draw.ellipse((145, 16, 185, 56), fill=(255, 236, 169))
    draw.polygon([(0, 88), (48, 46), (77, 68), (117, 39), (176, 81), (223, 53), (223, 105),
                  (0, 105)], fill=(78, 105, 121))
    for left in range(0, w, 17):
        top = int(rng.integers(60, 94))
        draw.rectangle((left, top, left + 16, 102), fill=(28, 54, 72))
        for line in range(top + 3, 98, 7):
            for start in (left + 2, left + 9):
                if rng.random() < 0.62:
                    draw.rectangle((start, line, start + 3, line + 2), fill=(250, 199, 113))
    draw.rectangle((0, 103, w, h), fill=(26, 84, 106))
    for i in range(21):
        start, line = int(rng.integers(0, w)), int(rng.integers(104, h))
        draw.line((start, line, start + 14, line), fill=(128, 166, 161))
    yield "harbor", "standard", np.array(harbor)

    # Smooth gradients with local, continuously varying spatial frequencies.
    wave = np.sin((x / 49.0) ** 2 + np.sin(y / 15.0))
    dist = np.hypot(x - w * 0.68, y - h * 0.42)
    gradient = np.stack((112 + 74 * wave + 40 * y / h, 146 + 90 * np.cos(dist / 29),
                         123 + 111 * np.sin(0.14 * dist + 0.2 * wave)), axis=2)
    yield "waves", "standard", _u8(gradient)

    # Repeating geometry, saturated colors, small high-contrast details.
    chart = Image.new("RGB", (w, h), (232, 230, 211))
    draw = ImageDraw.Draw(chart)
    for index, color in enumerate(("#16344D", "#DB6847", "#D1AA41", "#349989", "#205D92", "#522D50")):
        left, top = 9 + index % 3 * 70, 8 + index // 3 * 66
        draw.rounded_rectangle((left, top, left + 64, top + 60), 7, fill=color)
        draw.ellipse((left + 7, top + 8, left + 30, top + 31), fill="#FFF3D6")
        for i in range(3):
            draw.line((left + 9, top + 39 + 6 * i, left + 53 - 7 * i, top + 39 + 6 * i),
                      fill="#FFF3D6", width=i + 1)
    yield "cards", "standard", np.array(chart)
    # Genuine one-pixel texture conflicts with the spatial redundancy assumption.
    grain = rng.integers(18, 238, size=(h, w, 1), dtype=np.uint8)
    yield "microtexture", "stress", np.repeat(grain, 3, axis=2)


def _degrade(op, clean, level, rng):
    import numpy as np
    from PIL import Image, ImageFilter

    h, w = clean.shape[:2]
    if op == _BLIND:
        inp = _u8(clean + rng.normal(0, level, clean.shape))
        padded = np.pad(inp.astype(np.float32), ((1, 1), (1, 1), (0, 0)), mode="reflect")
        horizontal = padded[:, :-2] + 2 * padded[:, 1:-1] + padded[:, 2:]
        baseline = _u8((horizontal[:-2] + 2 * horizontal[1:-1] + horizontal[2:]) / 16.0)
    elif op == _PEER:
        inp = clean.copy()
        noise = rng.uniform(size=(h, w))
        mask = noise < level
        inp[mask] = rng.integers(0, 256, size=(int(mask.sum()), 3), dtype=np.uint8)
        inp[noise < level / 2] = 255
        inp[noise < level / 4] = 0
        baseline = np.array(Image.fromarray(inp).filter(ImageFilter.MedianFilter(3)))
    else:
        y, x = np.mgrid[:h, :w]
        center = rng.uniform(0.2, 0.8, size=2)
        r2 = (x / w - center[0]) ** 2 + (y / h - center[1]) ** 2
        field = level + (1 - level) * np.exp(-8 * r2)
        inp = _u8(clean * field[..., None])
        peak = np.maximum(inp.max(axis=2), 1).astype(np.float32) / 255.0
        baseline = _u8(inp * (peak ** -0.45)[..., None])
    return inp, baseline


def _scores(test, reference):
    import numpy as np
    delta = test.astype(np.float64) - reference
    mse = float(np.mean(delta ** 2))
    return {"mae": round(float(np.abs(delta).mean()), 6), "mse": round(mse, 8),
            "psnr_db": round(10 * math.log10(255 ** 2 / mse), 6) if mse else None}


def _summarize(cases, synthetic):
    def gain(key):
        diffs = [r["output"]["psnr_db"] - r[key]["psnr_db"] for r in cases
                 if r["output"]["psnr_db"] is not None and r[key]["psnr_db"] is not None]
        return round(sum(diffs) / len(diffs), 5) if diffs else None, len(diffs)

    n = len(cases)
    result = {"cases": n}
    for key in ("input", "baseline"):
        average, pairs = gain(key)
        result["mean_gain_vs_" + key + "_db"] = average
        result["finite_pairs_vs_" + key] = pairs
    result["wins_vs_both"] = sum(r["output"]["mse"] < min(r["input"]["mse"], r["baseline"]["mse"])
                                 for r in cases)
    if synthetic:
        result["synthetic_pass"] = (result["wins_vs_both"] > n // 2 and
                                    all((result["mean_gain_vs_" + key + "_db"] or 0) > 0
                                        for key in ("input", "baseline")))
    return result


def _preview(path, rows, seed):
    from PIL import Image, ImageDraw, ImageFont, ImageOps

    bg, fg, accent, muted = "#10232D", "#F5F1E6", "#80E3CC", "#B6CAD0"
    canvas = Image.new("RGB", (1060, 120 + 198 * len(rows)), bg)
    draw = ImageDraw.Draw(canvas)
    big = ImageFont.load_default(size=26)
    medium = ImageFont.load_default(size=17)
    small = ImageFont.load_default(size=14)
    draw.text((24, 18), "Image restoration   /   prototype checks", font=big, fill=fg)
    draw.text((24, 55), f"Seed {seed}     |     Selected higher-severity cases     |     RGB PSNR in dB, higher is better",
              font=small, fill=muted)
    for i, col in enumerate(("Degraded", "Baseline", "Prototype", "Reference")):
        draw.text((24 + 256 * i, 87), col, font=medium, fill=accent if i == 2 else fg)
    for j, (record, samples) in enumerate(rows):
        y = 118 + 198 * j
        label = record["op"].split(".")[-1] + "   /   " + record["scene"] + "   /   " + record["split"]
        draw.text((24, y), label, font=small, fill=accent)
        draw.text((536, y), "Baseline   /   " + record["baseline_name"], font=small, fill=muted)
        for i, sample in enumerate(samples):
            thumb = ImageOps.contain(Image.fromarray(sample), (240, 144), Image.Resampling.LANCZOS)
            x = 24 + 256 * i
            canvas.paste(thumb, (x + (240 - thumb.width) // 2, y + 21 + (144 - thumb.height) // 2))
            if i < 3:
                value = record[("input", "baseline", "output")[i]]["psnr_db"]
                desc = f"{value:.2f} dB" if value is not None else "exact match"
                draw.text((x, y + 168), desc, font=small, fill=accent if i == 2 else fg)
    canvas.save(path)
    return str(path)


def _benchmark(ctx, reference, seed):
    import numpy as np
    from PIL import Image, __version__ as pillow_version

    rng = np.random.default_rng(seed)
    scenes = list(_scenes(rng)) if reference is None else [("custom", "user", reference)]
    settings = {op: _params(op, {"src": "sample"}) for op in _TRIALS}
    report = {"version": 1, "seed": seed, "reference": "synthetic" if reference is None else "user",
              "settings": settings, "references": _REFERENCES, "cases": [],
              "libraries": {"numpy": np.__version__, "Pillow": pillow_version},
              "notes": ["8-bit RGB. A null PSNR means zero MSE. Mean dB gains use finite pairs.",
                        "Summary uses standard cases or the user image only. Stress data are separate.",
                        "No human ratings, paper replication or external dataset claims."]}
    examples, previews = {}, []
    for index, (scene, split, clean) in enumerate(scenes):
        if index == 0:
            path = ctx.out("reference.png")
            Image.fromarray(clean).save(path)
            examples["reference"] = str(path)
        for op, (name, kind, levels, baseline_name) in _TRIALS.items():
            for level in levels:
                degraded, baseline = _degrade(op, clean, level, rng)
                output, _, _ = _restore(op, degraded, settings[op])
                row = {"op": op, "scene": scene, "split": split, "degradation": kind, "level": level,
                       "width": clean.shape[1], "height": clean.shape[0], "baseline_name": baseline_name,
                       "input": _scores(degraded, clean), "baseline": _scores(baseline, clean),
                       "output": _scores(output, clean)}
                report["cases"].append(row)
                if level == levels[-1] and (index == 0 or split == "stress"):
                    previews.append((row, (degraded, baseline, output, clean)))
                    if index == 0:
                        path = ctx.out(name + ".png")
                        Image.fromarray(degraded).save(path)
                        examples[name] = str(path)
                        row["sample"] = path.name
    report["summary"] = {}
    report["stress"] = {}
    for op in _TRIALS:
        rows = [r for r in report["cases"] if r["op"] == op]
        report["summary"][op] = _summarize([r for r in rows if r["split"] != "stress"], reference is None)
        stress = [r for r in rows if r["split"] == "stress"]
        if stress:
            report["stress"][op] = _summarize(stress, False)
    return {"report": _save_json(ctx.out("report.json"), report),
            "preview": _preview(ctx.out("preview.png"), previews, seed),
            "summary": report["summary"], **examples}


def run(op: str, p: dict, ctx) -> dict:
    settings = _params(op, p)
    reference = _read_image(ctx.file(p["src"]), op == _BENCH) if "src" in p else None
    if op == _BENCH:
        return _benchmark(ctx, reference, **settings)
    import numpy as np
    from PIL import Image

    output, diagnostic, stats = _restore(op, reference, settings)
    stats["changed_pixels"] = int(np.any(output != reference, axis=2).sum())
    path = ctx.out("restored.png")
    Image.fromarray(output).save(path)
    result = {"image": str(path), "width": output.shape[1], "height": output.shape[0], "stats": stats}
    if op == _BLIND:
        result["model"] = _save_json(ctx.out("ridge.json"), diagnostic)
    else:
        key = "mask" if op == _PEER else "illumination"
        path = ctx.out(key + ".png")
        Image.fromarray(diagnostic).save(path)
        result[key] = str(path)
    return result
