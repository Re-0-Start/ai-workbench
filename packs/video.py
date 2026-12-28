"""Bounded local video editing with the workbench FFmpeg executable."""
import os
import re
import subprocess
import tempfile


def _number(lo, hi, default=None, description="", kind="number"):
    item = {"type": kind, "minimum": lo, "maximum": hi}
    if default is not None:
        item["default"] = default
    if description:
        item["description"] = description
    return item


def _int(lo, hi, default=None, description=""):
    return _number(lo, hi, default, description, "integer")


def _choice(*choices):
    return {"type": "string", "enum": list(choices), "default": choices[0]}


_SOURCE = {"type": "string", "format": "file",
           "description": "工作区内的 MP4、M4V、MOV、MKV、WebM 或 AVI 视频"}
_TIME = _number(0, 14400, description="秒，相对素材起点")
_END = _number(0.001, 14400, description="结束时间，单位秒，不包含该时刻。省略则到末尾")
_SIZE = _int(16, 4096, description="偶数像素")
_MODE = _choice("contain", "cover")
_MUTE = {"type": "boolean", "default": False, "description": "移除音轨"}
_COLOR = {"type": "string", "pattern": "^#[0-9a-fA-F]{6}$", "description": "RGB 十六进制颜色，如 #00FF00"}
_FACTOR = _number(0.125, 8, description="大于 1 快放，小于 1 慢放")
_PROFILE = _choice("h264", "vp9", "prores_hq")
_CLIP = {"type": "object", "properties": {"src": _SOURCE, "start": _TIME, "end": _END,
                                         "factor": {**_FACTOR, "default": 1}, "mute": _MUTE},
         "required": ["src"], "additionalProperties": False}
_RECT = {"type": "object", "properties": {"x": _int(0, 8192), "y": _int(0, 8192),
                                         "width": _int(2, 8192), "height": _int(2, 8192)},
         "required": ["x", "y", "width", "height"], "additionalProperties": False}
_LAYOUT = {"width": _SIZE, "height": _SIZE, "mode": _MODE, "crop": _RECT,
           "rotation": {"type": "integer", "enum": [0, 90, 180, 270], "default": 0,
                        "description": "顺时针旋转角度"},
           "mirror": {"type": "boolean", "default": False, "description": "水平镜像"},
           "x": _number(0, 1, 0.5, "水平对齐，0 靠左，1 靠右"),
           "y": _number(0, 1, 0.5, "垂直对齐，0 靠上，1 靠下"),
           "background": {**_COLOR, "default": "#000000"}}
_GRADE = {"preset": _choice("neutral", "warm", "cool", "film", "mono"),
          "brightness": _number(-0.5, 0.5, 0), "contrast": _number(0.1, 3, 1),
          "saturation": _number(0, 3, 1), "gamma": _number(0.2, 3, 1)}
_INFO = ["duration", "width", "height", "fps", "has_audio", "video_codec", "audio_codec"]
_MOVIE = ["video", *_INFO]
_IMAGE = ["image", "width", "height"]


def _spec(summary, tags, fields, example, outputs=_MOVIE, required=("src",)):
    inputs = {"src": _SOURCE} if "src" in required else {}
    inputs.update(fields)
    return {"summary": summary, "engine": "FFmpeg", "tags": ["视频", "video", *tags],
            "inputs": inputs, "required": list(required), "outputs": list(outputs),
            "requires": ["tool:ffmpeg"], "example": example}


SPECS = {
    "video.inspect": _spec(
        "读取时长、画幅、旋转、帧率与首条音视频流 / inspect media",
        ["探测", "音轨", "元数据", "probe"], {}, {"src": "input.mp4"},
        [*_INFO, "rotation", "display_width", "display_height", "sample_rate"]),
    "video.trim": _spec(
        "按秒精剪并同步裁切音轨 / accurate trim",
        ["剪辑", "分段", "切片", "cut"], {"start": _TIME, "end": _END, "mute": _MUTE},
        {"src": "input.mp4", "start": 0.5, "end": 2.0}),
    "video.soundtrack": _spec(
        "给动画或视频配乐、替换原声或混入旁白，自动对齐画面时长 / add or mix soundtrack",
        ["配乐", "配音", "音画合成", "加背景音乐", "替换音轨", "混音", "mux", "voiceover", "BGM"],
        {"audio": {"type": "string", "format": "file", "description": "工作区本地音频，如 sound.mix 或 sound.duck 的 WAV 输出"},
         "mode": _choice("replace", "mix"),
         "delay": _number(0, 14400, 0, "新音轨在视频中的起点，单位秒"),
         "audio_start": _number(0, 7200, 0, "从新音轨的第几秒开始取用"),
         "audio_end": _number(0.0001, 7200, description="新音轨的出点，默认取到音轨末尾"),
         "gain_db": _number(-60, 12, 0, "新音轨增益 dB"),
         "original_db": _number(-60, 12, 0, "混音模式下原声增益 dB"),
         "fade_in": _number(0, 60, 0, "新音轨淡入秒数"),
         "fade_out": _number(0, 60, 0, "新音轨在裁切后的末尾淡出秒数")},
        {"src": "input.mp4", "audio": "music.wav"},
        [*_MOVIE, "video_copied", "video_duration", "audio_start_time", "audio_end_time"],
        required=("src", "audio")),
    "video.reframe": _spec(
        "区域裁剪、转向、镜像、等比缩放补边或铺满 / crop rotate resize",
        ["竖屏", "横屏", "画幅", "裁切", "scale", "pad"],
        _LAYOUT,
        {"src": "input.mp4", "width": 1080, "height": 1920, "mode": "cover"},
        required=("src", "width", "height")),
    "video.join": _spec(
        "按时间线拼接异规格片段，匹配画面转场与音频交叉淡化 / join xfade",
        ["拼接", "混剪", "叠化", "转场", "concat", "crossfade"],
        {"clips": {"type": "array", "items": _CLIP, "minItems": 2, "maxItems": 12},
         "width": _SIZE, "height": _SIZE, "mode": _MODE, "fps": _int(1, 60, 30),
         "transition": _choice("cut", "fade", "fadeblack", "fadewhite", "dissolve",
                               "wipeleft", "wiperight", "slideleft", "slideright",
                               "smoothleft", "circleopen", "pixelize"),
         "transition_duration": _number(0.02, 10, 0.5, "每次重叠秒数，硬切时忽略"),
         "mute": _MUTE, "profile": _PROFILE},
        {"clips": [{"src": "a.mp4"}, {"src": "b.mp4"}], "transition": "fade"},
        [*_MOVIE, "timeline"], required=("clips",)),
    "video.speed": _spec(
        "同步快放或慢放，音频变速保调 / retime with pitch preservation",
        ["倍速", "慢动作", "变速", "tempo"],
        {"factor": _FACTOR,
         "fps": _number(1, 120, description="输出帧率，默认沿用素材帧率"), "mute": _MUTE},
        {"src": "input.mp4", "factor": 0.5}, required=("src", "factor")),
    "video.overlay": _spec(
        "定时叠加透明图片、画中画或绿幕抠像，保留底片音轨 / overlay chroma key",
        ["水印", "画中画", "绿幕", "色键", "合成", "keying", "logo"],
        {"layer": {"type": "string", "format": "file", "description": "PNG、JPEG 或视频前景"},
         "scale": _number(0.01, 1, 0.3, "前景可占用底片的宽高比例上限"),
         "x": _number(0, 1, 0.5, "水平对齐，0 靠左，1 靠右"),
         "y": _number(0, 1, 0.5, "垂直对齐，0 靠上，1 靠下"),
         "opacity": _number(0, 1, 1), "start": _TIME, "end": _END,
         "key": _COLOR, "similarity": _number(0.01, 1, 0.12, "色键容差"),
         "blend": _number(0, 1, 0.07, "色键边缘柔化")},
        {"src": "input.mp4", "layer": "logo.png", "scale": 0.2, "x": 0.95, "y": 0.95},
        required=("src", "layer")),
    "video.grade": _spec(
        "调节亮度、对比度、饱和度、伽马及色调风格 / color grade",
        ["调色", "黑白", "冷暖", "胶片", "color correction"],
        _GRADE,
        {"src": "input.mp4", "preset": "film", "saturation": 0.9}),
    "video.restore": _spec(
        "去隔行、时空降噪和细节锐化 / deinterlace denoise sharpen",
        ["修复", "降噪", "去隔行", "锐化", "restoration"],
        {"deinterlace": {"type": "boolean", "default": False, "description": "仅对隔行素材开启"},
         "denoise": _number(0, 8, 2, "时空降噪强度，0 关闭"),
         "sharpen": _number(0, 1.5, 0.3, "亮度平面锐化强度，0 关闭")},
        {"src": "input.mp4", "denoise": 2, "sharpen": 0.3}),
    "video.mask": _spec(
        "定时覆盖、模糊或像素化固定矩形区域 / timed region mask",
        ["遮挡", "打码", "马赛克", "局部模糊", "blur", "pixelate"],
        {"region": _RECT, "start": _TIME, "end": _END, "mode": _choice("solid", "blur", "pixelate"),
         "color": {**_COLOR, "default": "#000000"}, "strength": _int(2, 64, 16, "模糊半径或像素块大小")},
        {"src": "input.mp4", "region": {"x": 0, "y": 0, "width": 80, "height": 40}},
        required=("src", "region")),
    "video.stabilize": _spec(
        "双遍运动分析防抖或单遍平移校正 / stabilize handheld footage",
        ["防抖", "稳像", "手持", "vidstab", "deshake"],
        {"method": _choice("auto", "vidstab", "deshake"),
         "smoothing": _int(1, 60, 15, "vidstab 平滑半径，单位帧")},
        {"src": "input.mp4", "method": "auto"}, [*_MOVIE, "method"]),
    "video.export": _spec(
        "一次编码完成裁切、调色、音画淡入淡出及成片导出 / export transcode",
        ["转码", "成片", "母版", "淡入淡出", "H264", "VP9", "ProRes", "faststart"],
        {"profile": _PROFILE, "start": _TIME, "end": _END,
         "layout": {"type": "object", "properties": _LAYOUT, "required": ["width", "height"],
                    "additionalProperties": False},
         "grade": {"type": "object", "properties": _GRADE, "required": [], "additionalProperties": False},
         "fade_in": _number(0, 30, 0, "音画淡入秒数"), "fade_out": _number(0, 30, 0, "音画淡出秒数"),
         "fps": _number(1, 120, description="固定输出帧率，省略时沿用素材时间戳"),
         "mute": _MUTE},
        {"src": "input.mp4", "profile": "prores_hq"}),
    "video.frame": _spec(
        "按时间提取单帧 PNG / extract frame",
        ["截图", "封面", "海报", "snapshot"],
        {"time": _TIME, "width": _int(16, 4096, description="输出宽度，按比例计算高度")},
        {"src": "input.mp4", "time": 1.0}, _IMAGE),
    "video.contact_sheet": _spec(
        "等时抽帧生成 PNG 分镜索引及时间表 / contact sheet",
        ["故事板", "分镜", "缩略图", "九宫格", "storyboard"],
        {"columns": _int(1, 8, 4), "rows": _int(1, 8, 3), "tile_width": _int(48, 640, 320),
         "start": _TIME, "end": _END},
        {"src": "input.mp4", "columns": 4, "rows": 3}, [*_IMAGE, "timestamps"]),
    "video.scenes": _spec(
        "检测画面突变并生成可剪辑的镜头起止点 / scene cut detection",
        ["镜头", "场景检测", "切点", "shot detection"],
        {"threshold": _number(0.01, 0.99, 0.3, "分数越低越敏感"),
         "max_cuts": _int(1, 1000, 200)},
        {"src": "input.mp4", "threshold": 0.25}, ["cuts", "ranges", "truncated"]),
}


_DEMUX = {".mp4": "mov", ".mov": "mov", ".m4v": "mov", ".mkv": "matroska",
          ".webm": "matroska", ".avi": "avi", ".png": "png_pipe",
          ".jpg": "jpeg_pipe", ".jpeg": "jpeg_pipe"}
_STILLS = (".png", ".jpg", ".jpeg")
_MAX_PIXELS = 16777216
_MAX_SECONDS = 14400
_MAX_OUTPUT = 8 * 1024**3


def _params(data, schema):
    """Check all values before building filter expressions, including for direct imports."""
    if type(data) is not dict or set(data) - schema["inputs"].keys() or set(schema["required"]) - data.keys():
        raise ValueError("视频参数缺失或包含未知字段")
    result = {}
    for key, rule in schema["inputs"].items():
        if key not in data and "default" not in rule:
            continue
        value = data.get(key, rule.get("default"))
        kind = rule["type"]
        valid = False
        if kind in ("number", "integer"):
            valid = (type(value) in (int, float) and (kind == "number" or type(value) is int)
                     and rule.get("minimum", -360) <= value <= rule.get("maximum", 360))
        elif kind == "string":
            valid = (type(value) is str and 0 < len(value) <= 4096 and "\x00" not in value
                     and ("pattern" not in rule or re.fullmatch(rule["pattern"], value)))
        elif kind == "boolean":
            valid = type(value) is bool
        elif kind == "object":
            value = _params(value, {"inputs": rule["properties"], "required": rule["required"]})
            valid = True
        elif kind == "array" and type(value) is list and rule["minItems"] <= len(value) <= rule["maxItems"]:
            items = rule["items"]
            value = [_params(item, {"inputs": items["properties"], "required": items["required"]}) for item in value]
            valid = True
        if not valid or ("enum" in rule and value not in rule["enum"]):
            raise ValueError(f"视频参数 {key} 无效")
        result[key] = value
    return result


def _local(ctx, name, layer=False):
    if (name.startswith(("\\\\", "//")) or ":" in re.sub(r"^[A-Za-z]:[\\/]", "", name)):
        raise ValueError("仅支持工作区中的本地文件")
    path = ctx.file(name)
    ext = path.suffix.lower()
    if (str(path).startswith(("\\\\", "//")) or ext not in _DEMUX or
            (not layer and ext in _STILLS) or path.stat().st_size > 16 * 1024**3):
        raise ValueError("素材格式或大小超出限制")
    with path.open("rb") as f:
        header = f.read(16)
    signatures = {
        "mov": header[4:8] in (b"ftyp", b"wide", b"mdat", b"moov", b"free", b"skip"),
        "matroska": header.startswith(b"\x1a\x45\xdf\xa3"),
        "avi": header[:4] == b"RIFF" and header[8:12] == b"AVI ",
        "png_pipe": header.startswith(b"\x89PNG\r\n\x1a\n"),
        "jpeg_pipe": header.startswith(b"\xff\xd8\xff"),
    }
    if not signatures[_DEMUX[ext]]:
        raise ValueError("素材文件头与扩展名不匹配")
    return path


def _fmt(value):
    return f"{value:.9f}".rstrip("0").rstrip(".") or "0"


def _input(path, start=0, duration=None):
    demux = _DEMUX[path.suffix.lower()]
    args = ["-protocol_whitelist", "file", "-f", demux, "-max_streams", "32",
            "-max_pixels", str(_MAX_PIXELS), "-threads", "2"]
    if demux == "mov":
        args += ["-enable_drefs", "0", "-use_absolute_path", "0"]
    if start:
        args += ["-ss", _fmt(start)]
    if duration is not None:
        args += ["-t", _fmt(duration)]
    return [*args, "-i", str(path)]


def _call(ctx, args, mode="render", timeout=900, cwd=None):
    # Keep untrusted tags, paths and raw decoder logs out of results and exceptions.
    log = "info" if mode == "probe" else "error"
    cmd = [str(ctx.tool("ffmpeg")), "-hide_banner", "-nostdin", "-nostats", "-n",
           "-loglevel", log, "-max_alloc", "268435456", "-filter_threads", "2",
           "-filter_complex_threads", "2", *args]
    env = {**os.environ, "OMP_NUM_THREADS": "2", "AV_LOG_FORCE_NOCOLOR": "1"}
    env.pop("FFREPORT", None)
    env.pop("AV_LOG_FORCE_COLOR", None)
    with tempfile.TemporaryFile(dir=ctx.output) as capture:
        try:
            proc = subprocess.run(
                cmd, cwd=cwd or ctx.output, env=env, stdin=subprocess.DEVNULL,
                stdout=capture if mode in ("filters", "scenes", "packets") else subprocess.DEVNULL,
                stderr=capture if mode == "probe" else subprocess.DEVNULL, timeout=timeout,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=False,
            )
        except subprocess.TimeoutExpired:
            raise RuntimeError("FFmpeg 处理超时，请缩短素材或降低分辨率") from None
        except OSError:
            raise RuntimeError("FFmpeg 启动失败，请检查工具路径和文件名长度") from None
        if proc.returncode:
            if mode == "probe":
                raise ValueError("FFmpeg 未能读取视频轨道，请检查格式、视频流与文件完整性")
            raise RuntimeError("FFmpeg 处理失败，请检查素材完整性、磁盘空间及所选编解码器或滤镜")
        if mode == "packets" and capture.tell() >= 384 * 1024**2 - 4096:
            raise ValueError("视频帧索引超出大小限制")
        capture.seek(0)
        if mode == "packets":
            return _packet_times(capture)
        return capture.read(1024**2).decode("utf-8", "replace")


_STRIP = ["-map_metadata", "-1", "-map_metadata:s", "-1", "-map_chapters", "-1"]


def _probe(ctx, path):
    log = _call(ctx, [*_input(path), "-map", "0:V:0", "-map", "0:a:0?", *_STRIP,
                      "-c", "copy", "-t", "0", "-f", "null", "-"], "probe", timeout=25)
    source, _, chosen = log.rpartition("\nOutput #0, null")
    length = re.search(r"(?m)^  Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", source)
    duration = int(length[1]) * 3600 + int(length[2]) * 60 + float(length[3]) if length else 0
    video = re.search(r"(?m)^\s*Stream #0:0[^:\r\n]*: Video: ([\w]+)([^\r\n]*)", chosen)
    audio = re.search(r"(?m)^\s*Stream #0:1[^:\r\n]*: Audio: ([\w]+)([^\r\n]*)", chosen)
    size = video and re.search(r"(?:^|, )(\d{1,5})x(\d{1,5})\b", video[2])
    if not size or (path.suffix.lower() not in _STILLS and not 0 < duration <= _MAX_SECONDS):
        raise ValueError("无法确定视频画幅、时长或素材超过 4 小时")
    width, height = int(size[1]), int(size[2])
    sar = re.search(r"\bSAR (\d+):(\d+)", video[2])
    pixel_ratio = int(sar[1]) / int(sar[2]) if sar and int(sar[1]) and int(sar[2]) else 1
    rate = re.search(r"\b(\d+(?:\.\d+)?) fps\b", video[2]) or re.search(r"\b(\d+(?:\.\d+)?) tbr\b", video[2])
    sound = audio and re.search(r"(\d+) Hz", audio[2])
    rotation = re.search(r"display\s*matrix: rotation of (-?\d+(?:\.\d+)?)", chosen, re.IGNORECASE)
    angle = round(float(rotation[1])) % 360 if rotation else 0
    dw, dh = round(width * pixel_ratio), height
    if angle in (90, 270):
        dw, dh = dh, dw
    fps = float(rate[1]) if rate else 0
    if (min(width, height, dw, dh) < 1 or max(width, height, dw, dh) > 8192 or
            max(width * height, dw * dh) > _MAX_PIXELS or fps > 240):
        raise ValueError("输入分辨率或帧率超过处理限制")
    return {"width": width, "height": height, "duration": duration, "fps": fps,
            "has_audio": bool(audio), "video_codec": video[1], "audio_codec": audio[1] if audio else "",
            "sample_rate": int(sound[1]) if sound else 0, "rotation": angle,
            "display_width": dw, "display_height": dh}


def _span(p, info):
    start, end = p.get("start", 0), p.get("end", info["duration"])
    if start >= min(end, info["duration"]) or end > info["duration"] + 0.005:
        raise ValueError("起止时间须满足 0 ≤ 开始 < 结束 ≤ 素材时长")
    return start, min(end, info["duration"])


def _even(x):
    return max(2, round(x / 2) * 2)


def _offset(distance, anchor):
    return round(distance * anchor / 2) * 2


def _square(info):
    w, h = info["display_width"], info["display_height"]
    original = (info["width"], info["height"])
    if info["rotation"] in (90, 270):
        original = original[::-1]
    chain = [] if (w, h) == original else [f"scale={w}:{h}:flags=lanczos"]
    return [*chain, "setsar=1"], w, h


def _fit(sw, sh, width, height, mode, x=0.5, y=0.5, color="#000000"):
    if width % 2 or height % 2 or width * height > _MAX_PIXELS:
        raise ValueError("输出宽度和高度必须是限制范围内的偶数")
    if mode == "cover":
        # Crop before scaling to avoid enormous intermediates on narrow images.
        scale = min(sw / width, sh / height)
        cw, ch = min(sw, _even(width * scale)), min(sh, _even(height * scale))
        left = min(sw - cw, _offset(sw - cw, x))
        top = min(sh - ch, _offset(sh - ch, y))
        return [f"crop={cw}:{ch}:{left}:{top}:exact=1", f"scale={width}:{height}:flags=lanczos",
                "setsar=1"]
    ratio = min(width / sw, height / sh)
    w, h = _even(sw * ratio), _even(sh * ratio)
    left, top = _offset(width - w, x), _offset(height - h, y)
    return [f"scale={w}:{h}:flags=lanczos", "setsar=1",
            f"pad={width}:{height}:{left}:{top}:color=0x{color[1:]}"]


def _reframe(p, info):
    chain, w, h = _square(info)
    if "crop" in p:
        rect = p["crop"]
        x, y = rect["x"], rect["y"]
        if x + rect["width"] > w or y + rect["height"] > h:
            raise ValueError("裁剪矩形超出自动转正后的显示画幅")
        w, h = rect["width"], rect["height"]
        chain.append(f"crop={w}:{h}:{x}:{y}:exact=1")
    if p["rotation"] in (90, 270):
        w, h = h, w
        chain.append("transpose=clock" if p["rotation"] == 90 else "transpose=cclock")
    elif p["rotation"] == 180:
        chain.extend(["hflip", "vflip"])
    if p["mirror"]:
        chain.append("hflip")
    return [*chain, *_fit(w, h, p["width"], p["height"], p["mode"], p["x"], p["y"], p["background"])]


_CODECS = {
    "copy_mp4": ("mp4", ["-c:v", "copy", "-movflags", "+faststart"], ["-c:a", "aac", "-b:a", "192k"]),
    "copy_mov": ("mov", ["-c:v", "copy", "-movflags", "+faststart"], ["-c:a", "aac", "-b:a", "192k"]),
    "h264": ("mp4", ["-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
                     "-movflags", "+faststart"], ["-c:a", "aac", "-b:a", "192k"]),
    "vp9": ("webm", ["-c:v", "libvpx-vp9", "-b:v", "0", "-crf", "29", "-cpu-used", "3",
                     "-row-mt", "1", "-pix_fmt", "yuv420p"], ["-c:a", "libopus", "-b:a", "160k"]),
    "prores_hq": ("mov", ["-c:v", "prores_ks", "-profile:v", "3", "-pix_fmt", "yuv422p10le"],
                  ["-c:a", "pcm_s24le"]),
}
_PAD = "pad=ceil(iw/2)*2:ceil(ih/2)*2"


def _encode(ctx, args, audio, profile="h264", duration=_MAX_SECONDS, cwd=None):
    if not 0 < duration <= _MAX_SECONDS:
        raise ValueError("输出视频不能超过 4 小时")
    ext, video_opts, audio_opts = _CODECS[profile]
    path = ctx.out(f"edited.{ext}")
    if path.exists():
        raise FileExistsError("输出已存在")
    sound = [*audio_opts, "-ar", "48000", "-ac", "2"] if audio else ["-an"]
    try:
        _call(ctx, ["-xerror", *args, *_STRIP, *video_opts, *sound, "-threads:v", "3",
                    "-t", _fmt(duration), "-fs", str(_MAX_OUTPUT), str(path)], cwd=cwd)
        if not path.is_file() or path.stat().st_size >= _MAX_OUTPUT - 4096:
            raise RuntimeError("没有生成视频或文件达到 8 GiB 上限")
        result = _probe(ctx, path)
        if result["has_audio"] != audio:
            raise RuntimeError("输出音轨与请求不一致，请检查输入片段")
        return {"video": str(path), **result}
    except Exception:
        path.unlink(missing_ok=True)
        raise


def _simple(ctx, path, info, p, chain=(), *, start=0, duration=None, audio_filters=(), cwd=None):
    audio = info["has_audio"] and not p.get("mute", False)
    args = [*_input(path, start), "-map", "0:V:0", "-vf", ",".join([*chain, _PAD])]
    if audio:
        args += ["-map", "0:a:0"]
        if audio_filters:
            args += ["-af", ",".join(audio_filters)]
    return _encode(ctx, args, audio, p.get("profile", "h264"), duration or _MAX_SECONDS, cwd=cwd)


def _tempo(factor):
    if factor == 1:
        return []
    chain = []
    while factor > 2:
        chain.append("atempo=2")
        factor /= 2
    while factor < 0.5:
        chain.append("atempo=0.5")
        factor *= 2
    return [*chain, f"atempo={_fmt(factor)}"]


def _sync_audio(samples, tempo=()):
    # Restore stream offsets before tempo changes, then end on the timeline's exact sample.
    return ["aresample=48000:async=1:first_pts=0", "aformat=sample_fmts=fltp:channel_layouts=stereo",
            *tempo, f"apad=whole_len={samples}", f"atrim=end_sample={samples}", "asetpts=N/SR/TB"]


def _packet_times(stream):
    """Read the end of the picture track, even when audio outlasts it or B frames reorder."""
    num = den = end = count = 0
    for row in stream:
        if row.startswith(b"#tb 0:"):
            num, den = map(int, row.split(b":")[1].split(b"/"))
        elif row.startswith(b"0,"):
            fields = row.split(b",", 4)
            stamp = fields[2].strip()
            if stamp == b"N/A":
                stamp = fields[1].strip()
            if stamp == b"N/A":
                raise ValueError("无法读取视频包时间戳")
            end = max(end, int(stamp) + int(fields[3]))
            count += 1
    if not (0 < count <= _MAX_SECONDS * 240 and num > 0 and den > 0 and 0 < end * num <= den * _MAX_SECONDS):
        raise ValueError("无法确定有效的画面结束时间")
    return end * num / den, count


def _picture_clock(ctx, path):
    return _call(ctx, ["-xerror", *_input(path), "-map", "0:V:0", "-c:v", "copy",
                       "-frames:v", str(_MAX_SECONDS * 240 + 1), "-fs", str(384 * 1024**2),
                       "-f", "framecrc", "-"], mode="packets")


def _soundtrack(ctx, path, info, p):
    # Reuse the same signature checks, sample-rate conversion and sample-accurate
    # fades as sound.mix. The audio input is never treated as a filter argument.
    from packs import sound

    source = sound._source(ctx, p["audio"])
    duration, count = _picture_clock(ctx, path)
    samples = round(duration * 48000)
    offset = round(p["delay"] * 48000)
    if offset >= samples:
        raise ValueError("音轨延迟必须短于画面时长")
    total = sound._length(ctx, source)
    start = round(p["audio_start"] * 48000)
    end = round(p["audio_end"] * 48000) if "audio_end" in p else total
    if not 0 <= start < end <= total:
        raise ValueError("请在新音轨的时长范围内选择有效入出点")
    end = min(end, start + samples - offset)
    edit = {"start_s": start / 48000, "end_s": end / 48000, "gain_db": p["gain_db"],
            "fade_in_s": p["fade_in"], "fade_out_s": p["fade_out"], "curve": "tri"}
    track, length = sound._edit(sound._base(1, channels=2), edit, total)
    graph = sound._place(track, 1, offset, 2)
    finish = f",apad=whole_len={samples},atrim=end_sample={samples},asetpts=N/SR/TB"
    if p["mode"] == "mix" and info["has_audio"]:
        graph += (f"{finish}[added];[0:a:0]{','.join(_sync_audio(samples))},"
                  f"volume={_fmt(p['original_db'])}dB[orig];"
                  "[orig][added]amix=inputs=2:duration=first:normalize=0" + sound._LIMITER)
    elif p["gain_db"] > 0:
        graph += sound._LIMITER
    args = [*_input(path), *source, "-filter_complex", graph + finish + "[score]",
            "-map", "0:V:0", "-map", "[score]"]
    if info["video_codec"] in ("h264", "hevc", "mpeg4", "av1", "vp9"):
        profile = "copy_mp4"
    elif info["video_codec"] == "prores":
        profile = "copy_mov"
    else:
        profile = "h264"
        args += ["-vf", _PAD, "-fps_mode", "passthrough"]
    copied = profile.startswith("copy_")
    result = _encode(ctx, args, True, profile=profile)
    output = ctx.out("edited." + _CODECS[profile][0])
    try:
        actual, output_count = _picture_clock(ctx, output)
        if (abs(actual - duration) > 0.001 or (copied and output_count != count)
                or abs(result["duration"] - duration) > 0.025):
            raise RuntimeError("配乐后画面时长或视频包数量发生变化，请检查素材时间戳")
    except Exception:
        output.unlink(missing_ok=True)
        raise
    return {**result, "video_copied": copied, "video_duration": round(actual, 9),
            "audio_start_time": round(offset / 48000, 9), "audio_end_time": round((offset + length) / 48000, 9)}


def _speed(ctx, path, info, p):
    factor = p["factor"]
    fps = p.get("fps", min(120, info["fps"] or 30))
    seconds = info["duration"] / factor
    frames = max(1, round(seconds * fps))
    duration = frames / fps
    filters = ["settb=AVTB", f"setpts=PTS/{_fmt(factor)}", f"fps={_fmt(fps)}:start_time=0",
               f"tpad=stop_mode=clone:stop_duration={_fmt(duration)}", f"trim=end_frame={frames}"]
    sound = _sync_audio(round(48000 * duration), _tempo(factor))
    return _simple(ctx, path, info, p, filters, duration=duration, audio_filters=sound)


def _join(ctx, p):
    fps = p["fps"]
    cross = p["transition"] != "cut"
    overlap = max(1, round(p["transition_duration"] * fps)) if cross else 0
    if ("width" in p) != ("height" in p):
        raise ValueError("拼接时请同时指定宽度和高度，或一并省略")
    sources = {}
    clips = []
    for item in p["clips"]:
        path = _local(ctx, item["src"])
        if path not in sources:
            sources[path] = _probe(ctx, path)
        info = sources[path]
        start, end = _span(item, info)
        frames = round((end - start) * fps / item["factor"])
        if frames <= overlap or (clips and len(clips) < len(p["clips"]) - 1 and frames < 2 * overlap):
            raise ValueError("片段太短，请缩短转场或延长片段，避免前后转场相互重叠")
        clips.append((path, info, start, end, frames, item["factor"], item["mute"]))
    width = p.get("width", _even(clips[0][1]["display_width"]))
    height = p.get("height", _even(clips[0][1]["display_height"]))
    if (width * height * len(clips) > 48000000 or
            sum(c[1]["width"] * c[1]["height"] for c in clips) > 48000000):
        raise ValueError("并行解码像素数超出限制，请降低分辨率或分批拼接")
    audio = not p["mute"] and any(clip[1]["has_audio"] and not clip[6] for clip in clips)
    args, graph, timeline = [], [], []
    total = 0
    vlast, alast = "v0", "a0"
    for i, (path, info, start, end, frames, factor, mute) in enumerate(clips):
        args.extend(_input(path, start, end - start))
        filters, sw, sh = _square(info)
        filters.extend(_fit(sw, sh, width, height, p["mode"]))
        if factor != 1:
            filters.extend(["settb=AVTB", f"setpts=PTS/{_fmt(factor)}"])
        filters.extend([f"fps={fps}:start_time=0", f"tpad=stop_mode=clone:stop_duration={_fmt(frames/fps)}",
                        f"trim=end_frame={frames}", f"settb=1/{fps}", "setpts=N",
                        "format=yuv444p" if cross else "format=yuv420p"])
        graph.append(f"[{i}:V:0]{','.join(filters)}[v{i}]")
        if audio:
            samples = round(48000 * frames / fps)
            if info["has_audio"] and not mute:
                graph.append(f"[{i}:a:0]{','.join(_sync_audio(samples, _tempo(factor)))}[a{i}]")
            else:
                graph.append(f"anullsrc=r=48000:cl=stereo,atrim=end_sample={samples},"
                             f"aformat=sample_fmts=fltp[a{i}]")
        first = total - overlap if i else 0
        total = first + frames
        timeline.append({"start": round(first / fps, 6), "end": round(total / fps, 6),
                         "source_start": start, "source_end": end, "factor": factor})
        if cross and i:
            graph.append(f"[{vlast}][v{i}]xfade=transition={p['transition']}:"
                         f"duration={_fmt(overlap / fps)}:offset={_fmt(first / fps)}[vx{i}]")
            if audio:
                graph.append(f"[{alast}][a{i}]acrossfade=ns={round(48000 * overlap / fps)}[ax{i}]")
            vlast, alast = f"vx{i}", f"ax{i}"
    if not cross:
        pads = "".join(f"[v{i}]" + (f"[a{i}]" if audio else "") for i in range(len(clips)))
        graph.append(f"{pads}concat=n={len(clips)}:v=1:a={int(audio)}[joined]" + ("[sound]" if audio else ""))
        vlast, alast = "joined", "sound"
    args += ["-filter_complex", ";".join(graph), "-map", f"[{vlast}]"]
    if audio:
        args += ["-map", f"[{alast}]"]
    result = _encode(ctx, args, audio, profile=p["profile"], duration=total / fps)
    if abs(result["duration"] - total / fps) > max(0.06, 1.05 / fps):
        raise RuntimeError("合成时长与预期不符，请检查源素材时间戳")
    return {**result, "timeline": timeline}


def _overlay(ctx, path, info, p):
    start, end = _span(p, info)
    layer = _local(ctx, p["layer"], layer=True)
    overlay = _probe(ctx, layer)
    still = layer.suffix.lower() in _STILLS
    base, w, h = _square(info)
    sw, sh = overlay["display_width"], overlay["display_height"]
    ratio = min(w / sw, h / sh) * p["scale"]
    ow, oh = _even(sw * ratio), _even(sh * ratio)
    left, top = _offset(w - ow, p["x"]), _offset(h - oh, p["y"])
    fg = ["format=rgba"]
    if "key" in p:
        fg.append(f"colorkey=0x{p['key'][1:]}:{_fmt(p['similarity'])}:{_fmt(p['blend'])}")
    fg += [f"scale={ow}:{oh}:flags=lanczos", "setsar=1", "format=rgba",
           f"colorchannelmixer=aa={_fmt(p['opacity'])}", "settb=AVTB",
           f"setpts=PTS-STARTPTS+{_fmt(start)}/TB"]
    behavior = "eof_action=repeat:repeatlast=1" if still else "eof_action=pass:repeatlast=0"
    graph = (f"[0:V:0]{','.join(base)}[base];[1:V:0]{','.join(fg)}[fg];"
             f"[base][fg]overlay=x={left}:y={top}:{behavior}:"
             f"enable='gte(t,{_fmt(start)})*lt(t,{_fmt(end)})',{_PAD}[out]")
    args = [*_input(path), *_input(layer), "-filter_complex", graph, "-map", "[out]"]
    if info["has_audio"]:
        args += ["-map", "0:a:0"]
    return _encode(ctx, args, info["has_audio"], duration=info["duration"])


def _grade(p):
    presets = {
        "neutral": [],
        "warm": ["colorbalance=rm=0.065:gm=0.012:bm=-0.055:pl=1"],
        "cool": ["colorbalance=rm=-0.052:bm=0.072:pl=1"],
        "film": ["curves=all='0/0.045 0.23/0.21 0.75/0.80 1/0.96'",
                 "colorbalance=bs=0.055:rs=-0.03:rh=0.045:bh=-0.045:pl=1"],
        "mono": ["hue=s=0"],
    }
    return [*presets[p["preset"]],
            f"eq=brightness={_fmt(p['brightness'])}:contrast={_fmt(p['contrast'])}:"
            f"saturation={_fmt(p['saturation'])}:gamma={_fmt(p['gamma'])}"]


def _restore(p):
    chain = []
    if p["deinterlace"]:
        chain.append("bwdif=mode=send_frame:parity=auto:deint=all")
    level = p["denoise"]
    if level:
        chain.append(f"hqdn3d={_fmt(level)}:{_fmt(level * 0.75)}:{_fmt(level * 1.5)}:{_fmt(level * 1.125)}")
    if p["sharpen"]:
        chain.append(f"unsharp=5:5:{_fmt(p['sharpen'])}:3:3:0")
    if not chain:
        raise ValueError("至少选择一种修复处理")
    return chain


def _mask(ctx, path, info, p):
    start, end = _span(p, info)
    base, w, h = _square(info)
    rect = p["region"]
    x, y, rw, rh = rect["x"], rect["y"], rect["width"], rect["height"]
    if x + rw > w or y + rh > h:
        raise ValueError("遮罩超出转正后的画幅")
    window = f"enable='gte(t,{_fmt(start)})*lt(t,{_fmt(end)})'"
    if p["mode"] == "solid":
        base.append(f"drawbox=x={x}:y={y}:w={rw}:h={rh}:color=0x{p['color'][1:]}:t=fill:{window}")
        return _simple(ctx, path, info, p, base)
    strength = p["strength"]
    if p["mode"] == "blur":
        effect = f"gblur=sigma={strength}:steps=2"
    else:
        effect = (f"scale={max(1, rw // strength)}:{max(1, rh // strength)}:flags=area,"
                  f"scale={rw}:{rh}:flags=neighbor")
    graph = (f"[0:V:0]{','.join(base)},format=yuv444p,split[main][roi];"
             f"[roi]crop={rw}:{rh}:{x}:{y}:exact=1,{effect}[mask];"
             f"[main][mask]overlay=x={x}:y={y}:format=yuv444:{window},{_PAD}[out]")
    args = [*_input(path), "-filter_complex", graph, "-map", "[out]"]
    if info["has_audio"]:
        args += ["-map", "0:a:0"]
    return _encode(ctx, args, info["has_audio"])


def _export(ctx, path, info, p):
    start, end = _span(p, info)
    duration = end - start
    if p["fade_in"] + p["fade_out"] > duration + 1e-8:
        raise ValueError("淡入和淡出总时长不能超过片段时长")
    chain = _reframe(p["layout"], info) if "layout" in p else []
    if "fps" in p:
        chain.append(f"fps={_fmt(p['fps'])}")
    if "grade" in p:
        chain.extend(_grade(p["grade"]))
    sound = _sync_audio(round(duration * 48000))
    for direction, position in (("in", 0), ("out", duration - p["fade_out"])):
        seconds = p[f"fade_{direction}"]
        if seconds:
            ramp = f"t={direction}:st={_fmt(position)}:d={_fmt(seconds)}"
            chain.append(f"fade={ramp}")
            sound.append(f"afade={ramp}")
    return _simple(ctx, path, info, p, chain, start=start, duration=duration, audio_filters=sound)


def _stabilize(ctx, path, info, p):
    filters = _call(ctx, ["-filters"], mode="filters", timeout=15)
    two_pass = all(name in filters for name in ("vidstabdetect", "vidstabtransform"))
    method = p["method"]
    if method == "auto":
        method = "vidstab" if two_pass else "deshake"
    if min(info["display_width"], info["display_height"]) < 64:
        raise ValueError("稳像至少需要 64×64 像素")
    if method == "deshake" and "deshake" in filters:
        result = _simple(ctx, path, info, p, ["deshake=edge=mirror"])
    elif method == "vidstab" and two_pass:
        # CWD is private. No user paths have to be escaped for filter syntax.
        with tempfile.TemporaryDirectory(dir=ctx.output) as temp:
            _call(ctx, ["-xerror", *_input(path), "-map", "0:V:0", "-an",
                        "-vf", "vidstabdetect=shakiness=5:accuracy=12:result=motion.trf",
                        "-t", str(_MAX_SECONDS), "-f", "null", "-"], cwd=temp)
            chain = [f"vidstabtransform=input=motion.trf:smoothing={p['smoothing']}:"
                     "optzoom=1:interpol=bicubic", "unsharp=5:5:0.55:3:3:0.15"]
            result = _simple(ctx, path, info, p, chain, cwd=temp)
    else:
        raise RuntimeError("当前 FFmpeg 构建未包含所选稳像滤镜")
    return {**result, "method": method}


def _picture(ctx, path, info, p, sheet):
    start, stop = _span(p, info) if sheet else (p.get("time", 0), info["duration"])
    if start >= stop:
        raise ValueError("取帧时间必须早于视频结尾")
    if not sheet and info["fps"] > 0:
        # The final frame starts before the container's end timestamp.
        start = min(start, max(0, stop - 1 / info["fps"] - 0.005))
    width = p.get("tile_width", p.get("width", info["display_width"]))
    height = max(1, round(info["display_height"] * width / info["display_width"]))
    columns, rows = p.get("columns", 1), p.get("rows", 1)
    w, h = columns * width, rows * height
    if max(w, h) > 8192 or w * h > _MAX_PIXELS:
        raise ValueError("缩略图超出画布限制，请减小宽度或行列数")
    count = columns * rows
    interval = (stop - start) / count
    seek = start
    filters = []
    if sheet:
        if interval < 0.000001:
            raise ValueError("取帧间隔过短")
        # Include the frame that is still visible if the range begins between frames.
        lead = min(start, 1 / (info["fps"] or 24) + 0.005)
        seek -= lead
        filters += ["settb=AVTB", f"setpts=PTS-{_fmt(lead)}/TB",
                    f"tpad=stop_mode=clone:stop_duration={_fmt(interval + lead)}",
                    f"fps=fps={_fmt(1 / interval)}:start_time=0:round=near",
                    f"trim=end_frame={count}"]
    filters.extend([f"scale={width}:{height}:flags=lanczos", "setsar=1", "format=rgb24"])
    if sheet:
        filters.append(f"tile={columns}x{rows}:nb_frames={count}")
    out = ctx.out("sheet.png" if sheet else "frame.png")
    if out.exists():
        raise FileExistsError("输出已存在")
    try:
        _call(ctx, ["-xerror", *_input(path, seek, stop - seek), "-map", "0:V:0", "-an", *_STRIP,
                    "-vf", ",".join(filters), "-frames:v", "1", "-threads:v", "1", "-c:v", "png",
                    "-f", "image2pipe", str(out)])
        from aiwb.png_output import png_size
        if png_size(out) != (w, h):
            raise ValueError("该时间范围内没有可解码的画面，请稍微提前取帧")
    except Exception:
        out.unlink(missing_ok=True)
        raise
    result = {"image": str(out), "width": w, "height": h}
    if sheet:
        result["timestamps"] = [round(start + (i + 0.5) * interval, 6) for i in range(count)]
    return result


def _scenes(ctx, path, info, p):
    limit = p["max_cuts"]
    selector = (f"select='gt(scene,{_fmt(p['threshold'])})',"
                "metadata=mode=print:key=lavfi.scene_score:file=-")
    text = _call(ctx, ["-xerror", *_input(path), "-map", "0:V:0", "-an", "-vf", selector,
                       "-frames:v", str(limit + 1), "-fps_mode", "vfr", "-t", str(_MAX_SECONDS),
                       "-f", "null", "-"], mode="scenes")
    cuts = []
    for stamp, score in re.findall(r"pts_time:([0-9.eE+-]+)\s+lavfi\.scene_score=([0-9.]+)", text):
        point = float(stamp)
        if (cuts[-1]["time"] if cuts else 0) < point < info["duration"]:
            cuts.append({"time": point, "score": float(score)})
    points = [0, *(c["time"] for c in cuts[:limit]), info["duration"]]
    return {"cuts": cuts[:limit], "ranges": [{"start": x, "end": y} for x, y in zip(points, points[1:])],
            "truncated": len(cuts) > limit}


def run(op: str, p: dict, ctx) -> dict:
    if op not in SPECS:
        raise ValueError("未知视频操作")
    p = _params(p, SPECS[op])
    if op == "video.join":
        return _join(ctx, p)
    path = _local(ctx, p["src"])
    info = _probe(ctx, path)
    if op == "video.inspect":
        return info
    if op == "video.soundtrack":
        return _soundtrack(ctx, path, info, p)
    if op == "video.trim":
        start, end = _span(p, info)
        return _simple(ctx, path, info, p, start=start, duration=end - start,
                       audio_filters=_sync_audio(round((end - start) * 48000)))
    if op == "video.reframe":
        return _simple(ctx, path, info, p, _reframe(p, info))
    if op == "video.speed":
        return _speed(ctx, path, info, p)
    if op == "video.overlay":
        return _overlay(ctx, path, info, p)
    if op == "video.grade":
        return _simple(ctx, path, info, p, _grade(p))
    if op == "video.restore":
        return _simple(ctx, path, info, p, _restore(p))
    if op == "video.mask":
        return _mask(ctx, path, info, p)
    if op == "video.stabilize":
        return _stabilize(ctx, path, info, p)
    if op == "video.export":
        return _export(ctx, path, info, p)
    if op == "video.scenes":
        return _scenes(ctx, path, info, p)
    return _picture(ctx, path, info, p, op == "video.contact_sheet")
