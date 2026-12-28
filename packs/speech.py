"""Local Windows narration and offline, timecoded multilingual Whisper ASR."""
from __future__ import annotations

from array import array
import hashlib
import html
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import wave

__all__ = ["SPECS", "run"]

_MODEL = "ggml-base-q5_1.bin"
_CLI = "win-x64/whisper-cli.exe"
_FILES = {
    _MODEL: "422f1ae452ade6f30a004d7e5c6a43195e4433bc370bf23fac9cc591f01a8898",
    _CLI: "5d6dfed3346283b7deda6059540903c9fcffb438bdb9691dbbef8703215e74ab",
    "win-x64/whisper.dll": "9b97c86cc0980bf630c673916b2ab7a3f8f591bc8ed59361210d21d111b61e79",
    "win-x64/ggml.dll": "854b3c776bf7b5dfe12dc64206a81fece241582d49adff87346b934e1f006361",
    "win-x64/ggml-base.dll": "8d39c07aa87336605b9f635a620dca54717a05ee469a0a8360a98548c13f79f0",
    "win-x64/ggml-cpu-x64.dll": "c693e520294a5c4c664676d32a5adbd4dd4afc737abd7f722299833d46807ad1",
    "win-x64/ggml-cpu-haswell.dll": "4f73242546d21ac9d969d7f0b65b59425b6735f200a282217e4bcdb1241b7412",
    "win-x64/ggml-cpu-alderlake.dll": "ad8f82b0844638d32ae3430164253c2959c6ced3df91dfe537bf4a4659a78192",
}
_DEMUX = {
    ".wav": "wav", ".mp3": "mp3", ".flac": "flac", ".aac": "aac",
    ".ogg": "ogg", ".opus": "ogg", ".m4a": "mov", ".mp4": "mov",
    ".mov": "mov", ".m4v": "mov", ".mkv": "matroska", ".webm": "matroska",
    ".avi": "avi", ".mka": "matroska", ".aiff": "aiff", ".aif": "aiff",
}
_LIMIT_MS = 14_400_000
_LANG = {"type": "string", "pattern": "^(auto|[a-z]{2,3})$", "default": "auto",
         "description": "语言代码，例如 zh、en、ja。短片建议明确指定。"}
_CAPTIONS = ["subtitle", "vtt", "segments", "transcript", "count", "duration_ms", "language"]
_VOICE = {
    "voice": {"type": "string", "minLength": 1, "maxLength": 160,
              "description": "speech.voices 返回的 name，省略时按语言选择。"},
    "language": {**_LANG, "description": "auto 使用指定语音，未指定语音时按汉字或英文选择 zh 或 en。"},
    "rate": {"type": "integer", "minimum": -10, "maximum": 10, "default": 0},
    "volume": {"type": "integer", "minimum": 1, "maximum": 100, "default": 100},
}
_SPOKEN = ["audio", "voice", "culture", *_CAPTIONS]
_CUE = {"type": "object", "additionalProperties": False, "required": ["start_ms", "end_ms", "text"],
        "properties": {
            "index": {"type": "integer", "minimum": 1, "maximum": 10000},
            "start_ms": {"type": "integer", "minimum": 0, "maximum": _LIMIT_MS},
            "end_ms": {"type": "integer", "minimum": 1, "maximum": _LIMIT_MS},
            "text": {"type": "string", "minLength": 1, "maxLength": 2048},
        }}
SPECS = {
    "speech.voices": {
        "summary": "列出 Windows 已安装的离线桌面语音 / list local SAPI voices",
        "engine": "Windows System.Speech",
        "tags": ["语音包", "女声", "男声", "配音", "朗读", "TTS", "voice"],
        "inputs": {}, "required": [], "outputs": ["voices", "count"],
        "requires": ["os:win32"], "example": {},
    },
    "speech.synthesize": {
        "summary": "纯文本生成离线配音 WAV 和逐行同步字幕 / text to speech with timed captions",
        "engine": "Windows System.Speech",
        "tags": ["文字转语音", "文本转语音", "配音", "旁白", "朗读", "合成语音", "有声书", "TTS", "voiceover", "narration"],
        "inputs": {
            "text": {"type": "string", "minLength": 1, "maxLength": 12000,
                     "description": "每个非空行是一条字幕，最多 200 行，每行最多 2048 字符。仅纯文本。"},
            **_VOICE,
            "pause_ms": {"type": "integer", "minimum": 0, "maximum": 5000, "default": 200,
                         "description": "相邻非空行之间另加的静音毫秒数。"},
        },
        "required": ["text"], "outputs": _SPOKEN,
        "requires": ["os:win32"],
        "example": {"text": "早上好，欢迎来到北京。\n今天天气很好。", "language": "zh", "pause_ms": 350},
    },
    "speech.dub": {
        "summary": "按字幕时间码生成对白音轨，自动留白和限速配音 / timed subtitle dubbing",
        "engine": "Windows System.Speech + FFmpeg atempo",
        "tags": ["字幕配音", "定时配音", "配音对齐", "译制", "台词", "时间轴", "语音合成", "dub", "voiceover"],
        "inputs": {
            "cues": {"type": "array", "items": _CUE, "minItems": 1, "maxItems": 100,
                     "description": "post.subtitle_read 的 cues 或同格式数组，按时间排序且不重叠，合计不超过 12000 字符。"},
            **_VOICE,
            "max_speedup": {"type": "number", "minimum": 1, "maximum": 2, "default": 1.6,
                            "description": "语音超出时段时的最大加速倍数。1 表示不加速，超限会提示修改。"},
            "duration_ms": {"type": "integer", "minimum": 1, "maximum": _LIMIT_MS,
                            "description": "可选，整条音轨时长。至少到最后一条字幕结束，多出的部分补静音。"},
        },
        "required": ["cues"], "outputs": [*_SPOKEN, "adjusted", "timing"],
        "requires": ["os:win32", "tool:ffmpeg"],
        "example": {"language": "zh", "cues": [{"start_ms": 300, "end_ms": 4000, "text": "晚风吹过河面。"}]},
    },
    "speech.transcribe": {
        "summary": "本地音视频自动识别对白、提取文稿和时间轴字幕 / offline Whisper transcription",
        "engine": "FFmpeg + whisper.cpp b5907 CPU · multilingual base Q5_1",
        "tags": ["语音转文字", "语音识别", "视频转文字", "自动生成字幕", "自动字幕", "转录", "听写",
                 "提取台词", "转写", "中英字幕", "音频转文字", "ASR", "Whisper", "SRT", "WebVTT", "captions"],
        "inputs": {
            "src": {"type": "string", "format": "file", "minLength": 1, "maxLength": 2048,
                    "description": "本地音视频，支持 " + "、".join(_DEMUX) + "。"},
            "language": _LANG,
            "translate_to_english": {"type": "boolean", "default": False,
                                     "description": "将语音直接翻译成英文字幕，质量受小模型限制。"},
            "audio_track": {"type": "integer", "minimum": 0, "maximum": 31, "default": 0,
                            "description": "从 0 开始计数的音轨序号。"},
            "start_ms": {"type": "integer", "minimum": 0, "maximum": _LIMIT_MS, "default": 0,
                         "description": "转写起点，字幕保留源时间码。"},
            "duration_ms": {"type": "integer", "minimum": 100, "maximum": _LIMIT_MS,
                            "description": "可选，最多四小时。未填写时处理到结尾，超限会报错。"},
            "threads": {"type": "integer", "minimum": 1, "maximum": 8, "default": 4},
        },
        "required": ["src"], "outputs": [*_CAPTIONS, "source_language", "start_ms", "model"],
        "requires": ["os:win32", "tool:ffmpeg", *["resource:speech/" + name for name in _FILES]],
        "example": {"src": "interview.mp4", "language": "zh", "audio_track": 0},
    },
}


def _environment():
    # No inherited FFREPORT, GGML_BACKEND_PATH, project PATH or user PowerShell modules.
    keep = {"SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "PROGRAMFILES", "PROGRAMFILES(X86)",
            "PROGRAMDATA", "COMMONPROGRAMFILES", "USERPROFILE", "LOCALAPPDATA", "APPDATA",
            "TEMP", "TMP", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE"}
    env = {k: v for k, v in os.environ.items() if k.upper() in keep}
    system = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
    env["PATH"] = str(system)
    env["PSModulePath"] = str(system / "WindowsPowerShell/v1.0/Modules")
    return system, env


def _execute(args, folder, timeout, request=None):
    options = ({"input": json.dumps(request, ensure_ascii=False).encode("utf-8"), "stdout": subprocess.PIPE}
               if request is not None else {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL})
    return subprocess.run(args, cwd=folder, env=_environment()[1], stderr=subprocess.DEVNULL, timeout=timeout,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), **options)


# A fixed program. All names and narration are JSON on stdin; plain Speak(string)
# cannot load SSML audio references. The default audio output is never used.
_SAPI = r"""
$ErrorActionPreference = 'Stop'
[Console]::InputEncoding = [Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$job = ConvertFrom-Json -InputObject ([Console]::In.ReadToEnd())
Add-Type -AssemblyName System.Speech
$synth = [System.Speech.Synthesis.SpeechSynthesizer]::new()
try {
    $voices = @(
        foreach ($item in $synth.GetInstalledVoices()) {
            $v = $item.VoiceInfo
            if ($item.Enabled -and $v.Id -like 'TTS_MS_*' -and $v.Name -like 'Microsoft *') {
                [pscustomobject]@{name=$v.Name; culture=$v.Culture.Name; gender=$v.Gender.ToString()}
            }
        }
    )
    if ($job.list) {
        [Console]::Out.Write((ConvertTo-Json -InputObject $voices -Compress))
    } else {
        $selected = $voices | Where-Object {
            (-not $job.voice -or $_.name -eq $job.voice) -and
            ($job.language -eq 'auto' -or $_.culture.Split('-')[0] -eq $job.language)
        } | Select-Object -First 1
        if (-not $selected) { exit 22 }
        $synth.SelectVoice($selected.name)
        $synth.Rate = $job.rate
        $synth.Volume = $job.volume
        $fmt = [System.Speech.AudioFormat.SpeechAudioFormatInfo]::new(
            24000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen,
            [System.Speech.AudioFormat.AudioChannel]::Mono)
        $index = 0
        foreach ($line in $job.lines) {
            $path = [IO.Path]::Combine([Environment]::CurrentDirectory, "line-$index.wav")
            $synth.SetOutputToWaveFile($path, $fmt)
            $synth.Speak([string]$line)
            $synth.SetOutputToNull()
            $index++
        }
        [Console]::Out.Write((ConvertTo-Json -InputObject $selected -Compress))
    }
} finally {
    $synth.Dispose()
}
"""


def _sapi(folder, request):
    exe = _environment()[0] / "WindowsPowerShell/v1.0/powershell.exe"
    if not exe.is_file():
        raise RuntimeError("需要 Windows PowerShell 和 System.Speech 桌面语音。")
    proc = _execute([str(exe), "-NoProfile", "-NoLogo", "-NonInteractive", "-Command", _SAPI],
                    folder, 180, request)
    if proc.returncode == 22:
        raise ValueError("没有匹配的本地语音，请用 speech.voices 查看本机已启用的桌面语音。")
    if proc.returncode or not proc.stdout:
        raise RuntimeError("Windows 桌面语音调用失败，请检查本机 System.Speech 组件和可用语音。")
    return json.loads(proc.stdout.decode("utf-8-sig"))


def _stamp(ms, sep):
    seconds, millis = divmod(ms, 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02}{sep}{millis:03}"


def _captions(ctx, cues):
    if not cues:
        raise ValueError("未识别出语音，请检查是否静音、音轨选择以及所选语言。")
    if len(cues) > 10_000:
        raise ValueError("字幕超过 10000 条，请用 start_ms 和 duration_ms 拆分转写。")
    paths = {}
    for key, sep, name in [("subtitle", ",", "captions.srt"), ("vtt", ".", "captions.vtt")]:
        rows = ["WEBVTT\n"] if key == "vtt" else []
        for i, cue in enumerate(cues, 1):
            clock = _stamp(cue["start_ms"], sep) + " --> " + _stamp(cue["end_ms"], sep)
            text = html.escape(cue["text"], quote=False).replace("{\\", "&#123;\\")
            rows.append(f"{i}\n{clock}\n{text}\n")
        data = "\n".join(rows) + "\n"
        if len(data.encode("utf-8")) > 2 * 1024**2:
            raise ValueError("字幕超过 2 MiB，请拆分素材。")
        path = ctx.out(name)
        path.write_text(data, encoding="utf-8", newline="\n")
        paths[key] = str(path)
    transcript = ctx.out("transcript.txt")
    transcript.write_text("".join(c["text"] + "\n" for c in cues), encoding="utf-8", newline="\n")
    segments = ctx.out("segments.json")
    segments.write_text(json.dumps(cues, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return {**paths, "segments": str(segments), "transcript": str(transcript), "count": len(cues)}


def _speak(folder, p, lines):
    text = "\n".join(lines)
    lang = p.get("language", "auto")
    if lang == "auto" and not p.get("voice"):
        lang = "zh" if re.search(r"[\u3400-\u9fff]", text) else "en"
    voice = _sapi(folder, {"lines": lines, "voice": p.get("voice", ""), "language": lang,
                           "rate": p.get("rate", 0), "volume": p.get("volume", 100)})
    return {"voice": voice["name"], "culture": voice["culture"], "language": voice["culture"].split("-")[0]}


def _append_wave(output, path):
    with wave.open(str(path), "rb") as source:
        if source.getparams()[:3] != (1, 2, 24000) or not source.getnframes():
            raise RuntimeError("系统语音未生成预期的 24 kHz 单声道 PCM 音频。")
        remaining = source.getnframes()
        while remaining:
            count = min(remaining, 24_000)
            block = source.readframes(count)
            if len(block) != count * 2:
                raise RuntimeError("语音片段的 PCM 数据截断。")
            output.writeframesraw(block)
            remaining -= count
        if source.readframes(1):
            raise RuntimeError("语音片段包含不完整的 PCM 采样。")


def _synthesize(ctx, p, folder):
    text = p["text"]
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if (len(text) > 12_000 or not 1 <= len(lines) <= 200 or max(map(len, lines)) > 2048
            or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", text)):
        raise ValueError("请提供纯文本，最多 12000 字符、200 个非空行，每行最多 2048 字符。")
    voice = _speak(folder, p, lines)
    cues = []
    silence = bytes(48 * p.get("pause_ms", 200))
    result = folder / "narration.wav"
    with wave.open(str(result), "wb") as output:
        output.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
        for idx, line in enumerate(lines):
            if idx:
                output.writeframesraw(silence)
            # Use half-up at 24 samples/ms. Banker's rounding can add or lose
            # 1 ms when the requested inter-line silence is an odd number.
            begin = (output.tell() + 12) // 24
            _append_wave(output, folder / f"line-{idx}.wav")
            cues.append({"start_ms": begin, "end_ms": (output.tell() + 12) // 24, "text": line})
    audio = ctx.out("narration.wav")
    result.replace(audio)
    return {**_captions(ctx, cues), **voice, "audio": str(audio), "duration_ms": cues[-1]["end_ms"]}


def _fit(ctx, folder, index, slot, maximum):
    source = folder / f"line-{index}.wav"
    with wave.open(str(source), "rb") as f:
        frames = f.getnframes()
    if frames <= slot:
        return source, 1.0, frames
    # Verify the *actual* output length. atempo can be off by a few ms.
    ratio = frames / slot
    target = folder / f"fit-{index}.wav"
    for _ in range(3):
        if ratio > maximum:
            break
        speed = min(maximum, ratio * 1.01)
        args = [str(ctx.tool("ffmpeg")), "-hide_banner", "-nostdin", "-loglevel", "error", "-n",
                "-protocol_whitelist", "file", "-f", "wav", "-i", source.name,
                "-map_metadata", "-1", "-af", f"atempo={speed:.8f}", "-c:a", "pcm_s16le", target.name]
        if _execute(args, folder, 30).returncode:
            raise RuntimeError(f"第 {index + 1} 条配音调整语速失败。")
        with wave.open(str(target), "rb") as f:
            result = f.getnframes()
        if 0 < result <= slot:
            return target, speed, frames
        if speed == maximum:
            break
        target.unlink()
        ratio = min(maximum, speed * max(1.01, result / slot))
    raise ValueError(f"第 {index + 1} 条配音原长 {frames / 24:.0f} 毫秒，"
                     f"时段仅 {slot // 24} 毫秒，无法在限速内放入。请精简台词、提高语速或延长时段。")


def _pad_to(output, end_ms):
    remaining = end_ms * 24 - output.tell()
    if remaining < 0:
        raise RuntimeError("配音时间超出计划区间。")
    while remaining:
        block = min(remaining, 240_000)
        output.writeframesraw(bytes(2 * block))
        remaining -= block


def _dub(ctx, p, folder):
    cues, lines = [], []
    previous = 0
    for i, item in enumerate(p["cues"], 1):
        begin, end, text = item["start_ms"], item["end_ms"], item["text"].strip()
        if not previous <= begin < end <= _LIMIT_MS:
            raise ValueError(f"第 {i} 条字幕时间无效，请按起点排序、避免重叠且在四小时内结束。")
        if not text or len(text) > 2048 or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", text):
            raise ValueError(f"第 {i} 条字幕需要有效的纯文本。")
        text = "\n".join(line.strip() for line in text.splitlines() if line.strip())
        cues.append({"start_ms": begin, "end_ms": end, "text": text})
        lines.append(text)
        previous = end
    if not 1 <= len(cues) <= 100 or sum(map(len, lines)) > 12_000:
        raise ValueError("定时配音需 1 至 100 条字幕，合计最多 12000 字符。")
    duration = p.get("duration_ms", previous)
    if not previous <= duration <= _LIMIT_MS:
        raise ValueError("配音时长必须覆盖最后一条字幕，最长四小时。")
    voice = _speak(folder, p, lines)
    report = []
    result = folder / "dub.wav"
    with wave.open(str(result), "wb") as output:
        output.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
        for idx, cue in enumerate(cues):
            slot = (cue["end_ms"] - cue["start_ms"]) * 24
            source, speed, frames = _fit(ctx, folder, idx, slot, p.get("max_speedup", 1.6))
            _pad_to(output, cue["start_ms"])
            _append_wave(output, source)
            report.append({"index": p["cues"][idx].get("index", idx + 1), "speedup": round(speed, 6),
                           "original_ms": round(frames / 24, 3), "audio_end_ms": round(output.tell() / 24, 3),
                           "start_ms": cue["start_ms"], "end_ms": cue["end_ms"]})
        _pad_to(output, duration)
    audio, timing = ctx.out("dub.wav"), ctx.out("timing.json")
    result.replace(audio)
    timing.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
    return {**_captions(ctx, cues), **voice, "audio": str(audio), "duration_ms": duration,
            "adjusted": sum(r["speedup"] > 1 for r in report), "timing": str(timing)}


def _stage(ctx, folder):
    # Use only the listed DLLs, in a private directory. This also lets the
    # upstream CLI receive ASCII-relative model and audio names on CJK drives.
    root = ctx.root / "resources/speech"
    for name, expected in _FILES.items():
        source = root / name
        target = folder / source.name
        if not source.is_file():
            raise RuntimeError("缺少本地转写资源，请使用完整包中的 resources/speech 目录。")
        if source.stat().st_size > 60_000_000:
            raise RuntimeError("本地转写资源大小校验失败。")
        shutil.copyfile(source, target)
        with target.open("rb") as fh:
            if hashlib.file_digest(fh, "sha256").hexdigest() != expected:
                raise RuntimeError(f"本地转写资源 SHA-256 校验失败，请恢复原文件 {name}。")


def _decode(ctx, src, p, folder):
    demux = _DEMUX[src.suffix.lower()]
    args = [str(ctx.tool("ffmpeg")), "-hide_banner", "-nostdin", "-loglevel", "error", "-n",
            "-max_alloc", "268435456", "-filter_threads", "2", "-protocol_whitelist", "file",
            "-f", demux, "-max_streams", "32", "-threads", "2"]
    if demux == "mov":
        args += ["-enable_drefs", "0", "-use_absolute_path", "0"]
    if p.get("start_ms"):
        args += ["-ss", f'{p["start_ms"] / 1000:.3f}']
    duration = p.get("duration_ms", _LIMIT_MS + 1000)
    args += ["-i", str(src), "-t", f"{duration / 1000:.3f}", "-map", f'0:a:{p.get("audio_track", 0)}',
             "-map_metadata", "-1", "-map_chapters", "-1", "-vn", "-sn", "-dn",
             "-af", "aresample=16000:async=1:first_pts=0", "-ac", "1", "-ar", "16000",
             "-c:a", "pcm_s16le", "source.wav"]
    if _execute(args, folder, 900).returncode:
        raise ValueError("无法读取音轨，请检查本地音视频格式、完整性和 audio_track 序号。")
    return folder / "source.wav"


def _cues(data, start, length):
    result = []
    previous = 0
    for segment in data["transcription"]:
        text = " ".join(segment["text"].split())
        if not text or text in {"[BLANK_AUDIO]", "[NO_SPEECH]"}:
            continue
        timing = segment["offsets"]
        begin, end = max(previous, int(timing["from"])), min(length, int(timing["to"]))
        if end <= begin:
            continue
        result.append({"start_ms": start + begin, "end_ms": start + end, "text": text})
        previous = end
    return result


def _chunks(audio):
    # Keep only ten minutes of PCM in the recognizer at once. Look for a
    # quiet 100 ms interval near each cut, keeping every sample exactly once.
    rate = 16_000
    limit = rate * 600
    total = audio.getnframes()
    while audio.tell() < total:
        pos = audio.tell()
        end = total
        if total - pos > limit:
            audio.setpos(pos + limit - 4 * rate)
            candidates = []
            for _ in range(40):
                middle = audio.tell() + rate // 20
                samples = array("h", audio.readframes(rate // 10))
                candidates.append((sum(map(abs, samples)), middle))
            end = min(candidates)[1]
            audio.setpos(pos)
        pcm = audio.readframes(end - pos)
        if len(pcm) != (end - pos) * 2:
            raise ValueError("解码后的音轨不完整。")
        if pcm.strip(b"\0"):
            yield round(pos / 16), round(end / 16) - round(pos / 16), pcm


def _transcribe(ctx, p, folder):
    src = ctx.file(p["src"])
    if src.suffix.lower() not in _DEMUX or not 0 < src.stat().st_size <= 32 * 1024**3:
        raise ValueError("需要支持的本地音视频文件，最大 32 GiB。")
    lang = p.get("language", "auto")
    if not re.fullmatch(r"(?:auto|[a-z]{2,3})", lang):
        raise ValueError("请指定 auto 或 Whisper 语言代码。")
    _stage(ctx, folder)
    wav = _decode(ctx, src, p, folder)
    start = p.get("start_ms", 0)
    translate = p.get("translate_to_english", False)
    captions = []
    with wave.open(str(wav), "rb") as audio:
        duration = round(audio.getnframes() / 16)
        if duration > _LIMIT_MS:
            raise ValueError("一次最多转写四小时，请指定 start_ms 和 duration_ms。")
        if duration < 100:
            raise ValueError("所选音轨片段不足 100 毫秒，请检查起点和时长。")
        for offset, length, pcm in _chunks(audio):
            with wave.open(str(folder / "clip.wav"), "wb") as clip:
                clip.setparams((1, 2, 16_000, 0, "NONE", "not compressed"))
                clip.writeframes(pcm)
            path = folder / "asr.json"
            path.unlink(missing_ok=True)
            args = [str(folder / Path(_CLI).name), "-ng", "-m", _MODEL, "-l", lang,
                    "-t", str(p.get("threads", 4)), "-f", "clip.wav", "-oj", "-of", "asr", "-np", "-sns"]
            if translate:
                args.append("-tr")
            if (_execute(args, folder, 1800).returncode or not path.is_file()
                    or path.stat().st_size > 8 * 1024**2):
                raise RuntimeError("Whisper 转写失败，请核对语言代码、本机 x64 运行环境和可用内存。")
            data = json.loads(path.read_text("utf-8"))
            found = _cues(data, start + offset, length)
            if found and lang == "auto":
                lang = data["result"]["language"]
            captions.extend(found)
    return {**_captions(ctx, captions), "start_ms": start, "duration_ms": duration,
            "source_language": lang, "language": "en" if translate else lang, "model": _MODEL}


def run(op: str, p: dict, ctx) -> dict:
    if op not in SPECS:
        raise ValueError("未登记的语音操作。")
    with tempfile.TemporaryDirectory(prefix="speech-", dir=ctx.output) as tmp:
        folder = Path(tmp)
        if op == "speech.voices":
            voices = _sapi(folder, {"list": True})
            return {"voices": voices, "count": len(voices)}
        if op == "speech.synthesize":
            return _synthesize(ctx, p, folder)
        if op == "speech.dub":
            return _dub(ctx, p, folder)
        return _transcribe(ctx, p, folder)
