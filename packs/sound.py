"""Bounded local soundtrack operations. Graphs are built from typed values only."""

import array
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import wave
from fractions import Fraction
from pathlib import Path

__all__ = ["SPECS", "run"]

_RATE = 48000
_SECONDS = 7200
_MAX_SAMPLES = _RATE * _SECONDS
_CODECS = {
    "wav16": ("wav", "pcm_s16le"),
    "wav24": ("wav", "pcm_s24le"),
    "flac": ("flac", "flac", "-sample_fmt", "s32", "-bits_per_raw_sample", "24"),
    "mp3": ("mp3", "libmp3lame", "-b:a", "192k"),
    "m4a": ("m4a", "aac", "-b:a", "192k"),
    "opus": ("opus", "libopus", "-b:a", "160k"),
}


def _num(low, high, default=None, desc="", kind="number"):
    schema = {"type": kind, "minimum": low, "maximum": high}
    if default is not None:
        schema["default"] = default
    if desc:
        schema["description"] = desc
    return schema


def _choice(options, default, desc=""):
    return {"type": "integer" if type(default) is int else "string", "enum": options,
            "default": default, "description": desc}


def _items(schema, low, high):
    return {"type": "array", "items": schema, "minItems": low, "maxItems": high}


def _object(fields, required):
    return {"type": "object", "properties": fields, "required": required, "additionalProperties": False}


_FILE = {"type": "string", "format": "file", "minLength": 1, "maxLength": 2048,
         "description": "工作区内的本地音频或含音轨的视频 / local media"}
_SRC = {"src": _FILE, "stream": _num(0, 31, 0, "音轨序号，从 0 起 / audio stream index", "integer")}
_OUTPUT = {
    "format": _choice(list(_CODECS), "wav16", "交付格式 / output codec"),
    "sample_rate": _choice([16000, 44100, 48000], 48000, "输出采样率 Hz，Opus 仅支持 48000"),
    "channels": _choice([1, 2], 2, "输出声道，1 单声道，2 立体声"),
}
_DELIVERY = {
    "target_lufs": _num(-36, -9, -16, "综合响度目标 LUFS / integrated loudness"),
    "peak_dbtp": _num(-9, 0, -1.5, "真峰值上限 dBTP / true peak ceiling"),
    "lra_lu": _num(1, 50, 11, "目标响度范围 LU / loudness range"),
}
_MASTER_RESULT = ("before", "after", "within_target", "checks", "mode", "target",
                  "pre_gain_db", "adjustment_db")
_CLIP = {
    "start_s": _num(0, _SECONDS, 0, "素材入点，秒"),
    "end_s": _num(0.0001, _SECONDS, desc="素材出点，秒，省略则到结尾"),
    "fade_in_s": _num(0, _SECONDS, 0, "淡入秒数"),
    "fade_out_s": _num(0, _SECONDS, 0, "淡出秒数"),
    "gain_db": _num(-90, 18, 0, "增益 dB"),
    "curve": _choice(["tri", "qsin", "hsin"], "qsin", "淡化曲线，线性、四分之一正弦、半正弦"),
}
_REDUCTION = {
    "reduction_db": _num(0.01, 30, 9, "频谱降噪量 dB"),
    "noise_floor_db": _num(-80, -20, -50, "初始噪声底 dB"),
    "track_noise": {"type": "boolean", "default": True, "description": "跟踪变化的噪声底"},
}
_BAND = _object({"hz": _num(20, 20000), "gain_db": _num(-18, 18), "q": _num(0.1, 30, 1)},
                ["hz", "gain_db"])
_TRACK = _object({**_SRC, **_CLIP, "at_s": _num(0, _SECONDS, 0, "在时间线上的放置位置，秒"),
                  "pan": _num(-1, 1, 0, "立体声平衡，-1 全左，+1 全右")}, ["src"])
_CUE = _object({"frame": _num(0, 1000000, kind="integer"), "hz": _num(80, 8000, 1000),
                "gain_db": _num(-60, -3, -15), "length_ms": _num(4, 500, 40),
                "label": {"type": "string", "maxLength": 128, "default": ""}}, ["frame"])


def _spec(summary, tags, fields, example, required=("src",), extra=(), *, analysis=False, cues=False):
    return {"summary": summary, "engine": "Python PCM" if cues else "FFmpeg",
            "tags": ["音频", "soundtrack", *tags],
            "inputs": fields if analysis or cues else {**fields, **_OUTPUT},
            "required": list(required), "outputs": (["report"] if analysis else ["audio"]) + ["duration_s", *extra],
            "requires": [] if cues else ["tool:ffmpeg"], "example": example}


SPECS = {
    "sound.analyze": _spec(
        "测量综合响度、真峰值与静音区间 / loudness and silence analysis",
        ["音量", "静音检测", "EBU R128", "LUFS", "QC"],
        {**_SRC, "silence_db": _num(-90, -10, -45, "静音门限 dBFS"),
         "min_silence_s": _num(0.1, 60, 0.3, "最短静音秒数")},
        {"src": "voice.wav", "min_silence_s": 0.4},
        extra=("integrated_lufs", "peak_dbtp", "lra_lu", "silences", "silence_count",
               "silence_duration_s", "truncated"), analysis=True),
    "sound.extract": _spec(
        "提取指定音轨、转换格式与采样率 / extract audio and transcode",
        ["提取音频", "音轨", "转码", "重采样", "WAV", "FLAC", "AAC", "MP3", "Opus"],
        _SRC, {"src": "scene.mp4", "stream": 0, "format": "wav24"}),
    "sound.trim": _spec(
        "按采样点裁剪、淡入淡出与增益 / trim and fade",
        ["音频剪辑", "淡入", "淡出", "音量"],
        {**_SRC, **_CLIP}, {"src": "music.wav", "start_s": 1.5, "end_s": 8, "fade_out_s": 0.75}),
    "sound.normalize": _spec(
        "双遍响度归一并复测交付文件 / two-pass loudness mastering",
        ["母带", "响度标准化", "音量统一", "EBU R128", "LUFS", "true peak"],
        {**_SRC, **_DELIVERY}, {"src": "mix.wav", "target_lufs": -16, "peak_dbtp": -1.5},
        extra=_MASTER_RESULT),
    "sound.denoise": _spec(
        "频谱降噪并可单独试听去除的声音 / spectral denoise and residue",
        ["底噪", "降噪", "嘶声", "FFT", "noise reduction"],
        {**_SRC, **_REDUCTION, "residue": {"type": "boolean", "default": False,
                                          "description": "仅导出去掉的部分，以检查误伤"}},
        {"src": "voice.wav", "noise_floor_db": -48, "reduction_db": 8}),
    "sound.equalize": _spec(
        "多段参数均衡与限幅 / parametric equalizer",
        ["均衡器", "调音", "滤波", "EQ"],
        {**_SRC, "bands": _items(_BAND, 1, 10)},
        {"src": "voice.wav", "bands": [{"hz": 280, "gain_db": -2, "q": 1.1},
                                        {"hz": 3200, "gain_db": 2}]}, required=("src", "bands")),
    "sound.dialogue": _spec(
        "对白清理、压缩、响度交付与复测 / dialogue cleanup and mastering",
        ["配音", "人声", "旁白", "播客", "工频", "speech", "compressor"],
        {**_SRC, **_REDUCTION, **_DELIVERY,
         "hum_hz": _choice([0, 50, 60], 0, "工频及二次谐波陷波，0 关闭"),
         "highpass_hz": _num(40, 180, 75, "高通频率 Hz")},
        {"src": "voice.wav", "hum_hz": 50, "target_lufs": -18},
        extra=_MASTER_RESULT),
    "sound.mix": _spec(
        "按时间线叠加多轨、调整声像和淡化 / multitrack mix",
        ["多轨混音", "声像", "配乐", "音效", "混录"],
        {"tracks": _items(_TRACK, 2, 12)},
        {"tracks": [{"src": "music.wav", "gain_db": -12},
                    {"src": "voice.wav", "at_s": 0.5, "fade_in_s": 0.05}]}, required=("tracks",)),
    "sound.duck": _spec(
        "旁白触发背景乐自动压低并恢复 / voice sidechain ducking",
        ["配乐", "人声闪避", "自动避让", "侧链压缩", "音乐"],
        {"voice": _FILE, "music": _FILE, "voice_at_s": _num(0, _SECONDS, 0),
         "voice_db": _num(-60, 12, 0), "music_db": _num(-60, 12, -6),
         "threshold_db": _num(-58, -1, -29), "ratio": _num(1, 20, 5),
         "attack_ms": _num(0.1, 1000, 15), "release_ms": _num(10, 5000, 450)},
        {"voice": "voice.wav", "music": "music.wav", "voice_at_s": 1}, required=("voice", "music")),
    "sound.join": _spec(
        "顺序拼接音频并交叉淡化 / join with crossfades",
        ["音频合并", "转场", "交叉淡入淡出", "concat"],
        {"parts": _items(_FILE, 2, 12), "crossfade_s": _num(0, 60, 0, "相邻素材重叠秒数")},
        {"parts": ["intro.wav", "music.wav"], "crossfade_s": 0.5}, required=("parts",)),
    "sound.retime": _spec(
        "独立控制速度与音高并对齐时长 / independent tempo and pitch",
        ["变速不变调", "调音高", "时间拉伸", "音效", "time stretch"],
        {**_SRC, "speed": _num(0.25, 4, 1, "速度倍率"), "semitones": _num(-12, 12, 0, "移调半音数")},
        {"src": "effect.wav", "speed": 0.8, "semitones": -3}),
    "sound.cues": _spec(
        "从动画帧号生成提示音轨和同步表 / frame-accurate cue track",
        ["帧同步", "打点", "节拍", "动画", "拟音", "click track"],
        {"fps": _choice(["8", "10", "12", "15", "16", "18", "20", "24000/1001", "24", "25",
                         "30000/1001", "30", "48", "50", "60000/1001", "60", "120"],
                        "25", "有理帧率，按从 0 起的绝对帧号计算"),
         "length_frames": _num(1, 1000000, kind="integer", desc="总帧数，时长最多 30 分钟"),
         "cues": _items(_CUE, 1, 1024)},
        {"fps": "24", "length_frames": 96, "cues": [{"frame": 12, "label": "起跳"},
                                                      {"frame": 48, "label": "落地", "hz": 660}]},
        required=("length_frames", "cues"), extra=("sheet",), cues=True),
}


def _validated(value, spec, key):
    """Check nested parameters even when used directly by Python clients."""
    kind = spec["type"]
    if kind == "object":
        fields = spec["properties"]
        if not isinstance(value, dict) or set(value) - fields.keys() or set(spec["required"]) - value.keys():
            raise ValueError(f"{key} 包含未知字段或缺少必填参数")
        return {k: _validated(value[k] if k in value else rule["default"], rule, f"{key}.{k}")
                for k, rule in fields.items() if k in value or "default" in rule}
    if kind == "array":
        if not isinstance(value, list) or not spec["minItems"] <= len(value) <= spec["maxItems"]:
            raise ValueError(f"{key} 数组长度无效")
        return [_validated(v, spec["items"], f"{key}[{i}]") for i, v in enumerate(value)]
    if kind == "boolean":
        valid = type(value) is bool
    elif kind == "string":
        valid = (type(value) is str and spec.get("minLength", 0) <= len(value) <= spec.get("maxLength", 2048)
                 and "\0" not in value)
    else:
        valid = ((type(value) is int or (kind == "number" and type(value) is float and math.isfinite(value)))
                 and spec.get("minimum", -1e8) <= value <= spec.get("maximum", 1e8))
    if not valid or ("enum" in spec and value not in spec["enum"]):
        raise ValueError(f"{key} 类型或取值范围无效")
    return value


def _click_track(p, ctx):
    fps = Fraction(p["fps"])
    total = round(p["length_frames"] * _RATE / fps)
    if total > 1800 * _RATE:
        raise ValueError("提示音轨最长 30 分钟")
    cues = []
    for cue in sorted(p["cues"], key=lambda c: c["frame"]):
        if cue["frame"] >= p["length_frames"]:
            raise ValueError("提示点必须落在时间线范围内，首帧是 0")
        start = round(cue["frame"] * _RATE / fps)
        duration = min(total - start, round(cue["length_ms"] * _RATE / 1000))
        cues.append({**cue, "sample": start, "time_s": round(start / _RATE, 8), "samples": duration})
    audio = ctx.out("cues.wav")
    sheet = ctx.out("cues.json")
    # One conservative gain across the entire cue track prevents coincident
    # clicks from clipping and preserves the relative level across blocks.
    edges = []
    for cue in cues:
        level = 10 ** (cue["gain_db"] / 20)
        edges.extend([(cue["sample"], level), (cue["sample"] + cue["samples"], -level)])
    active = maximum = 0
    for _, delta in sorted(edges):
        active += delta
        maximum = max(maximum, active)
    gain = min(1, 0.95 / maximum)
    # Mix only a second at a time, including tails from the preceding block.
    with wave.open(str(audio), "wb") as dest:
        dest.setparams((1, 2, _RATE, 0, "NONE", "not compressed"))
        hits, upcoming = [], 0
        for pos in range(0, total, _RATE):
            count = min(total - pos, _RATE)
            # Cues are sorted by start sample. Retain tails in their original mix order.
            hits = [c for c in hits if c["sample"] + c["samples"] > pos]
            while upcoming < len(cues) and cues[upcoming]["sample"] < pos + count:
                hits.append(cues[upcoming])
                upcoming += 1
            if not hits:
                dest.writeframesraw(bytes(count * 2))
                continue
            # Silence outside this span needs no floating-point mix or PCM conversion.
            left = max(0, hits[0]["sample"] - pos)
            right = min(count, max(c["sample"] + c["samples"] for c in hits) - pos)
            data = [0.0] * (right - left)
            for c in hits:
                at = c["sample"] - pos
                n = c["samples"]
                amplitude = 32767 * gain * 10 ** (c["gain_db"] / 20)
                omega = math.tau * c["hz"] / _RATE
                for i in range(max(-at, 0), min(n, count - at)):
                    envelope = min(1, i / 48) * (1 - i / n) ** 3
                    data[at + i - left] += amplitude * math.sin(omega * i) * envelope
            frames = array.array("h", (max(-32767, min(32767, round(v))) for v in data))
            if sys.byteorder == "big":
                frames.byteswap()
            dest.writeframesraw(bytes(2 * left) + frames.tobytes() + bytes(2 * (count - right)))
    result = {"fps": p["fps"], "length_frames": p["length_frames"], "samples": total,
              "mix_gain_db": round(20 * math.log10(gain), 5),
              "duration_s": round(total / _RATE, 8), "sample_rate": _RATE, "cues": cues}
    sheet.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    return {"audio": str(audio), "sheet": str(sheet), "duration_s": result["duration_s"], "count": len(cues)}


_DEMUX = {
    ".wav": "wav", ".aiff": "aiff", ".aif": "aiff", ".flac": "flac", ".mp3": "mp3",
    ".ogg": "ogg", ".oga": "ogg", ".opus": "ogg", ".aac": "aac",
    ".m4a": "mov", ".m4b": "mov", ".mp4": "mov", ".mov": "mov", ".m4v": "mov",
    ".mkv": "matroska", ".mka": "matroska", ".webm": "matroska", ".avi": "avi",
}


def _check_local(name):
    name = name.strip().replace("\\", "/")
    tail = name[2:] if re.match(r"^[a-zA-Z]:/", name) else name
    if name.startswith("//") or ":" in tail or any(ord(c) < 32 for c in name):
        raise ValueError("仅接受工作区本地文件，禁止 URL 和网络共享路径")


def _input(path):
    _check_local(str(path))
    demux = _DEMUX.get(path.suffix.lower())
    if not demux or not 0 < path.stat().st_size <= 16 * 1024 ** 3:
        raise ValueError("媒体格式不受支持、文件为空或超过 16 GiB")
    with path.open("rb") as stream:
        h = stream.read(16)
    # Reject even a renamed playlist before spawning a process. The forced
    # demuxer below also keeps a forged signature from selecting a playlist.
    valid = {
        "wav": h[:4] in (b"RIFF", b"RF64", b"BW64") and h[8:12] == b"WAVE",
        "aiff": h[:4] == b"FORM" and h[8:12] in (b"AIFF", b"AIFC"),
        "flac": h.startswith((b"fLaC", b"ID3")),
        "mp3": h.startswith(b"ID3") or (len(h) >= 2 and h[0] == 255 and (h[1] & 224) == 224),
        "aac": h.startswith(b"ID3") or (len(h) >= 2 and h[0] == 255 and (h[1] & 246) == 240),
        "ogg": h.startswith(b"OggS"), "matroska": h.startswith(b"\x1aE\xdf\xa3"),
        "mov": h[4:8] in (b"ftyp", b"moov", b"mdat", b"wide", b"free", b"skip", b"styp"),
        "avi": h[:4] == b"RIFF" and h[8:12] == b"AVI ",
    }
    if not valid[demux]:
        raise ValueError("文件头与扩展名不匹配，禁止播放列表和清单文件")
    args = ["-protocol_whitelist", "file", "-f", demux, "-max_streams", "64",
            "-threads", "2", "-probesize", "16777216", "-analyzeduration", "15000000"]
    if demux == "mov":
        args += ["-enable_drefs", "0", "-use_absolute_path", "0"]
    return [*args, "-i", str(path)]


def _source(ctx, name):
    _check_local(name)
    return _input(ctx.file(name))


def _invoke(ctx, sources, graph, output=None, p=None, *, measure=False):
    args = [str(ctx.tool("ffmpeg")), "-hide_banner", "-nostdin", "-nostats", "-n",
            "-v", "info" if measure else "error", "-progress", "pipe:1", "-xerror",
            "-max_alloc", "268435456", "-filter_threads", "2", "-filter_complex_threads", "2"]
    for source in sources:
        args.extend(source)
    # Dynamic loudnorm can advance the final timestamp to a 100 ms boundary.
    # Derive the delivery clock and progress values from actual samples.
    args += ["-filter_complex", graph + ",asetpts=N/SR/TB[aiout]", "-map", "[aiout]", "-map_metadata", "-1",
             "-map_metadata:s:a", "-1", "-map_chapters", "-1", "-vn", "-sn", "-dn", "-threads", "2"]
    if output is None:
        args += ["-f", "null", "-"]
    else:
        args += ["-ar", str(p["sample_rate"]), "-c:a", *_CODECS[p["format"]][1:], str(output)]
    env = {**os.environ, "AV_LOG_FORCE_NOCOLOR": "1", "OMP_NUM_THREADS": "2"}
    env.pop("FFREPORT", None)
    env.pop("AV_LOG_FORCE_COLOR", None)
    with tempfile.TemporaryFile(dir=ctx.output) as capture:
        try:
            result = subprocess.run(
                args, cwd=ctx.output, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=capture if measure else subprocess.DEVNULL, timeout=900, check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except subprocess.TimeoutExpired:
            raise RuntimeError("音频处理超时，请分段处理") from None
        # Never replay input tags, untrusted stream descriptions or full command lines.
        if result.returncode:
            raise RuntimeError("FFmpeg 无法处理该音轨，请检查素材完整性、音轨序号及编码支持")
        if capture.tell() > 24 * 1024 ** 2:
            raise ValueError("分析日志过长，请分段或提高最短静音时长")
        capture.seek(0)
        log = capture.read().decode("utf-8", errors="replace")
    times = re.findall(rb"(?m)^out_time_us=(\d+)", result.stdout)
    if not times or not int(times[-1]):
        raise ValueError("没有可用音频样本")
    return round(int(times[-1]) * _RATE / 1_000_000), log


def _base(index=0, stream=0, channels=None):
    layout = {1: "mono", 2: "stereo", None: "mono|stereo"}[channels]
    return (f"[{index}:a:{stream}]aformat=sample_fmts=fltp:sample_rates={_RATE}:channel_layouts={layout},"
            f"atrim=end_sample={_MAX_SAMPLES + _RATE},asetpts=N/SR/TB")


def _bounded(count):
    if not 0 < count <= _MAX_SAMPLES:
        raise ValueError("音轨或结果不能为空，时长最长两小时")
    return count


def _length(ctx, source, stream=0):
    count, _ = _invoke(ctx, [source], _base(stream=stream))
    return _bounded(count)


def _scalar(x):
    return f"{x:.9f}".rstrip("0").rstrip(".") or "0"


def _seconds(samples):
    return round(samples / _RATE, 8)


def _stats(log):
    # Only an actual filter summary after the output header is of interest.
    matches = re.findall(r'(?m)^\[Parsed_loudnorm_\d+ @ [^\]\r\n]+\]\s*(\{[^{}]{1,1400}\})', log)
    if not matches:
        raise RuntimeError("FFmpeg 未返回可解析的响度数据")
    stats = json.loads(matches[-1])
    numbers = {}
    for name in ("input_i", "input_tp", "input_lra", "input_thresh", "target_offset"):
        value = float(stats[name])
        numbers[name] = value if math.isfinite(value) else None
    public = {"integrated_lufs": numbers["input_i"], "peak_dbtp": numbers["input_tp"],
              "lra_lu": numbers["input_lra"], "threshold_lufs": numbers["input_thresh"]}
    mode = stats.get("normalization_type")
    return public, numbers, mode if mode in ("linear", "dynamic") else "unknown"


def _quiet(log, duration_s):
    silence = []
    start = None
    for mode, val in re.findall(
            r"(?m)^\[Parsed_silencedetect_\d+ @ [^\]\r\n]+\]\s+silence_(start|end):\s+([0-9.e+-]+)", log):
        stamp = max(0.0, min(float(val), duration_s))
        if mode == "start":
            start = stamp
        elif start is not None and stamp > start:
            silence.append({"start_s": start, "end_s": stamp, "duration_s": round(stamp - start, 8)})
            start = None
    if start is not None and duration_s > start:
        silence.append({"start_s": start, "end_s": duration_s, "duration_s": round(duration_s - start, 8)})
    return silence


def _normalizer(p, measured=None):
    graph = (f"loudnorm=I={_scalar(p.get('target_lufs', -16))}:TP={_scalar(p.get('peak_dbtp', -1.5))}"
             f":LRA={_scalar(p.get('lra_lu', 11))}:print_format=json")
    if measured is not None:
        mapping = {"measured_I": "input_i", "measured_TP": "input_tp", "measured_LRA": "input_lra",
                   "measured_thresh": "input_thresh", "offset": "target_offset"}
        if any(v is None or not -99 <= v <= 99 for v in measured.values()):
            raise ValueError("素材太短、静音或电平不足，无法获得可靠响度，请检查音频")
        graph += ":linear=true" + "".join(f":{k}={_scalar(measured[v])}" for k, v in mapping.items())
    return graph


def _analyze(ctx, p, source):
    graph = (_base(stream=p["stream"]) + f",silencedetect=n={_scalar(p['silence_db'])}dB"
             f":d={_scalar(p['min_silence_s'])}," + _normalizer(p))
    count, log = _invoke(ctx, [source], graph, measure=True)
    duration = _seconds(_bounded(count))
    public, _, _ = _stats(log)
    quiet = _quiet(log, duration)
    report = {"duration_s": duration, **public, "silence_db": p["silence_db"],
              "min_silence_s": p["min_silence_s"], "silences": quiet, "silence_count": len(quiet),
              "silence_duration_s": round(sum(item["duration_s"] for item in quiet), 8)}
    path = ctx.out("analysis.json")
    path.write_text(json.dumps(report, indent=2, allow_nan=False), encoding="utf-8")
    return {**report, "report": str(path), "silences": quiet[:500], "truncated": len(quiet) > 500}


_LIMITER = ",alimiter=limit=0.891251:level=0:latency=1:attack=5:release=60"


def _edit(graph, track, total):
    start = round(track["start_s"] * _RATE)
    end = round(track["end_s"] * _RATE) if "end_s" in track else total
    fade_in = round(track["fade_in_s"] * _RATE)
    fade_out = round(track["fade_out_s"] * _RATE)
    if not 0 <= start < end <= total:
        raise ValueError("音频入点与出点需依次位于原素材范围内")
    if fade_in + fade_out > end - start:
        raise ValueError("淡入和淡出总时长不能超过裁剪后的片段")
    graph += f",atrim=start_sample={start}:end_sample={end},asetpts=N/SR/TB"
    if track["gain_db"]:
        graph += f",volume={_scalar(track['gain_db'])}dB"
    if fade_in:
        graph += f",afade=t=in:ss=0:ns={fade_in}:curve={track['curve']}"
    if fade_out:
        graph += f",afade=t=out:ss={end - start - fade_out}:ns={fade_out}:curve={track['curve']}"
    return graph, end - start


def _clean(p, n, dialogue):
    graph = ""
    if dialogue:
        graph += f",highpass=f={_scalar(p['highpass_hz'])}:p=2"
        if p["hum_hz"]:
            for harmonic in (1, 2):
                graph += f",bandreject=f={p['hum_hz'] * harmonic}:t=q:w=20"
    # At 48 kHz the FFT overlap is two 600-sample hops. Flush the tail,
    # discard the warm-up, and reset the timeline before any further work.
    delay = 1200
    output_mode = "n" if p.get("residue") else "o"
    graph += (f",apad=pad_len={delay + 600},afftdn=nr={_scalar(p['reduction_db'])}"
              f":nf={_scalar(p['noise_floor_db'])}:tn={int(p['track_noise'])}:gs=5:om={output_mode}"
              f",atrim=start_sample={delay}:end_sample={n + delay},asetpts=N/SR/TB")
    if dialogue:
        graph += (",equalizer=f=280:t=q:w=1.1:g=-1.8,equalizer=f=3100:t=q:w=0.85:g=1.5"
                  ",acompressor=threshold=0.125:ratio=2.5:attack=12:release=175:knee=2.5:makeup=1.15")
    return graph


def _retime(p, n):
    if n < 4800:
        raise ValueError("独立变速移调需要至少 0.1 秒的素材")
    samples = _bounded(round(n / p["speed"]))
    rate = round(_RATE * 2 ** (p["semitones"] / 12))
    graph = f",asetrate={rate},aresample={_RATE}" if rate != _RATE else ""
    tempo = p["speed"] * _RATE / rate
    if abs(tempo - 1) > 1e-9:
        count = math.ceil(abs(math.log2(tempo)))
        graph += f",atempo={_scalar(tempo ** (1 / count))}" * count
    graph += f",apad=whole_len={samples},atrim=end_sample={samples},asetpts=N/SR/TB"
    return graph, samples


def _place(graph, index, offset, channels):
    if not offset:
        return graph
    # A generated prefix streams silence without an in-memory multiminute delay buffer.
    layout = "mono" if channels == 1 else "stereo"
    return (f"{graph}[clip{index}];anullsrc=r={_RATE}:cl={layout},atrim=end_sample={offset},"
            f"aformat=sample_fmts=fltp[lead{index}];[lead{index}][clip{index}]"
            f"concat=n=2:v=0:a=1,asetpts=N/SR/TB")


def _combine(ctx, op, p):
    if op == "sound.duck":
        tracks = [{"src": p["music"], "gain_db": p["music_db"]},
                  {"src": p["voice"], "gain_db": p["voice_db"], "at_s": p["voice_at_s"]}]
    elif op == "sound.join":
        tracks = [{"src": src} for src in p["parts"]]
    else:
        tracks = p["tracks"]
    sources = [_source(ctx, track["src"]) for track in tracks]
    graph = ""
    lengths = []
    cache = {}
    for i, (source, track) in enumerate(zip(sources, tracks)):
        stream = track.get("stream", 0)
        cache_key = (source[-1], stream)
        if cache_key not in cache:
            cache[cache_key] = _length(ctx, source, stream)
        length = cache[cache_key]
        chain = _base(i, stream, p["channels"])
        if op == "sound.mix":
            chain, length = _edit(chain, track, length)
            pos = track["pan"]
            if pos:
                if p["channels"] != 2:
                    raise ValueError("调整声像需要立体声输出")
                left, right = 1 - max(0, pos), 1 + min(0, pos)
                chain += f",pan=stereo|c0={_scalar(left)}*c0|c1={_scalar(right)}*c1"
        elif op == "sound.duck":
            chain += f",volume={_scalar(track['gain_db'])}dB"
        offset = round(track.get("at_s", 0) * _RATE)
        lengths.append(_bounded(length + offset))
        graph += _place(chain, i, offset, p["channels"]) + f"[a{i}];"
    labels = "".join(f"[a{i}]" for i in range(len(tracks)))
    n = max(lengths)
    if op == "sound.join":
        overlap = round(p["crossfade_s"] * _RATE)
        if any(overlap * (1 if i in (0, len(tracks) - 1) else 2) > size
               for i, size in enumerate(lengths)):
            raise ValueError("交叉淡化超过可用片段长度，中间片段需容纳两次淡化")
        n = _bounded(sum(lengths) - overlap * (len(tracks) - 1))
        if not overlap:
            graph += f"{labels}concat=n={len(tracks)}:v=0:a=1"
        else:
            graph += "[a0]"
            for i in range(1, len(tracks)):
                graph += f"[a{i}]acrossfade=ns={overlap}:c1=qsin:c2=qsin"
                if i < len(tracks) - 1:
                    graph += f"[joined{i}];[joined{i}]"
            graph += _LIMITER
    elif op == "sound.duck":
        # The key must run to the bed's end or sidechaincompress can truncate it.
        graph += (f"[a1]asplit=2[key][voice];[key]apad=whole_len={n}[keypad];"
                  f"[a0][keypad]sidechaincompress=threshold={_scalar(10 ** (p['threshold_db'] / 20))}"
                  f":ratio={_scalar(p['ratio'])}:attack={_scalar(p['attack_ms'])}"
                  f":release={_scalar(p['release_ms'])}:link=maximum:detection=rms[bed];"
                  "[bed][voice]amix=inputs=2:duration=longest:normalize=0" + _LIMITER)
    else:
        graph += f"{labels}amix=inputs={len(tracks)}:duration=longest:normalize=0" + _LIMITER
    return sources, graph, n


def _single(ctx, op, p):
    source = _source(ctx, p["src"])
    graph = _base(stream=p["stream"], channels=p["channels"])
    if op == "sound.normalize":
        # Its measurement pass already provides a bounded sample count.
        return [source], graph, None
    n = _length(ctx, source, p["stream"])
    if op == "sound.trim":
        graph, n = _edit(graph, p, n)
        if p["gain_db"] > 0:
            graph += _LIMITER
    elif op in ("sound.denoise", "sound.dialogue"):
        graph += _clean(p, n, op == "sound.dialogue")
    elif op == "sound.equalize":
        for band in p["bands"]:
            graph += (f",equalizer=f={_scalar(band['hz'])}:t=q:w={_scalar(band['q'])}"
                      f":g={_scalar(band['gain_db'])}")
        graph += _LIMITER
    elif op == "sound.retime":
        effects, n = _retime(p, n)
        graph += effects + _LIMITER
    return [source], graph, n


def _master(ctx, p, sources, graph, output):
    count, first = _invoke(ctx, sources, graph + "," + _normalizer(p), measure=True)
    _bounded(count)
    before, measured, _ = _stats(first)
    # K-weighted loudness can exceed 0 LUFS even with legal PCM amplitudes.
    # FFmpeg accepts measured_I only up to zero. Re-measure with headroom and
    # apply the identical pre-gain to pass two, preserving the original report.
    pre_gain = 0
    if measured["input_i"] is not None and measured["input_i"] >= 0:
        pre_gain = -math.ceil(measured["input_i"]) - 3
        graph += f",volume={pre_gain}dB"
        _, calibrated = _invoke(ctx, sources, graph + "," + _normalizer(p), measure=True)
        _, measured, _ = _stats(calibrated)
    second = graph + "," + _normalizer(p, measured)
    trim_gain = 0
    for attempt in range(2):
        tail = f",aresample={p['sample_rate']}"
        if trim_gain:
            tail += f",volume={_scalar(trim_gain)}dB"
        _, log = _invoke(ctx, sources, second + tail, output, p, measure=True)
        _, _, mode = _stats(log)
        _, verification = _invoke(ctx, [_input(output)], _base() + "," + _normalizer(p), measure=True)
        after, _, _ = _stats(verification)
        if after["integrated_lufs"] is None or after["peak_dbtp"] is None:
            raise ValueError("交付文件响度不可测，请检查素材是否过短、静音或接近静音")
        headroom = p["peak_dbtp"] - after["peak_dbtp"]
        delta = p["target_lufs"] - after["integrated_lufs"]
        # Lossy encoding can introduce inter-sample overs. Correct from source,
        # never by recompressing the first encoded file.
        if attempt == 0:
            if headroom < 0:
                trim_gain = round(min(headroom - 0.2, delta), 4)
            elif abs(delta) > 0.3:
                trim_gain = round(min(3, max(-3, delta), max(0, headroom - 0.5)), 4)
            if trim_gain:
                output.unlink()
                continue
        break
    checks = {"loudness": abs(delta) <= 0.5, "peak": headroom >= 0,
              "lra": after["lra_lu"] is not None and after["lra_lu"] <= p["lra_lu"]}
    return count, {"before": before, "after": after, "mode": mode, "adjustment_db": trim_gain,
                   "pre_gain_db": pre_gain, "within_target": all(checks.values()), "checks": checks,
                   "target": {k: p[k] for k in _DELIVERY}}


def run(op: str, p: dict, ctx) -> dict:
    if op not in SPECS:
        raise ValueError("未知音频操作")
    spec = SPECS[op]
    p = _validated(p, _object(spec["inputs"], spec["required"]), op)
    if op == "sound.cues":
        return _click_track(p, ctx)
    if op == "sound.analyze":
        return _analyze(ctx, p, _source(ctx, p["src"]))
    if p["format"] == "opus" and p["sample_rate"] != _RATE:
        raise ValueError("Opus 输出采样率应选 48000 Hz")
    if op in ("sound.mix", "sound.duck", "sound.join"):
        sources, graph, count = _combine(ctx, op, p)
    else:
        sources, graph, count = _single(ctx, op, p)
    suffix = _CODECS[p["format"]][0]
    dest = ctx.out(op.split(".")[1] + "." + suffix)
    if dest.exists():
        raise ValueError("输出文件已存在，请使用新的运行目录")
    extra = {}
    with tempfile.TemporaryDirectory(dir=ctx.output) as scratch:
        staging = Path(scratch) / dest.name
        if op in ("sound.normalize", "sound.dialogue"):
            count, extra = _master(ctx, p, sources, graph, staging)
        else:
            _invoke(ctx, sources, graph, staging, p)
        if not staging.is_file() or staging.stat().st_size < 32:
            raise RuntimeError("音频交付文件为空")
        staging.rename(dest)
    return {"audio": str(dest), "duration_s": _seconds(count),
            "sample_rate": p["sample_rate"], "channels": p["channels"], "format": p["format"], **extra}
