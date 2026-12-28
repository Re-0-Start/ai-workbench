"""Original algorithmic scoring, stereo Foley, and passive Standard MIDI File I/O."""
from __future__ import annotations

import bisect
import collections
from fractions import Fraction
import itertools
import json
import math
import random
import re
import struct
import wave

__all__ = ["SPECS", "run"]

_SR = 48000
_PPQ = 960
_MAX = 120 * _SR
_FPS = ["8", "10", "12", "15", "16", "18", "20", "24000/1001", "24", "25",
        "30000/1001", "30", "48", "50", "60000/1001", "60", "120"]
_PARTS = {  # channel (zero-based), GM program, relative level
    "keys": (0, 0, .48), "strings": (1, 48, .25), "bass": (2, 33, .54),
    "motif": (3, 11, .45), "drums": (9, 0, .52),
}
_SOUNDS = {"whoosh": .85, "riser": 2.1, "impact": 1.4, "click": .09, "confirm": .62,
           "error": .42, "chime": 1.5, "footstep": .37, "knock": .28, "page": .51, "rain": 5.0}
_PITCH = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
_CHORDS = {
    "": (0, 4, 7, 12), "m": (0, 3, 7, 12), "7": (0, 4, 7, 10), "maj7": (0, 4, 7, 11),
    "m7": (0, 3, 7, 10), "sus2": (0, 2, 7, 12), "sus4": (0, 5, 7, 12),
    "add9": (0, 4, 7, 14), "madd9": (0, 3, 7, 14), "6": (0, 4, 7, 9),
    "m6": (0, 3, 7, 9), "9": (0, 4, 10, 14), "maj9": (0, 4, 11, 14),
    "m9": (0, 3, 10, 14), "dim": (0, 3, 6, 12), "m7b5": (0, 3, 6, 10),
}


def _number(lo, hi, default=None, text="", *, integer=False):
    result = {"type": "integer" if integer else "number", "minimum": lo, "maximum": hi}
    if default is not None:
        result["default"] = default
    if text:
        result["description"] = text
    return result


def _enum(values, default=None, text=""):
    result = {"type": "string", "enum": list(values)}
    if default is not None:
        result["default"] = default
    if text:
        result["description"] = text
    return result


def _rows(props, required, limit):
    return {"type": "array", "minItems": 1, "maxItems": limit, "items": {
        "type": "object", "properties": props, "required": required, "additionalProperties": False}}


def _spec(summary, tags, inputs, required, outputs, example, audio=True):
    return {"summary": summary, "engine": "Python + NumPy" if audio else "Python SMF",
            "tags": ["音乐", "配乐", *tags], "inputs": inputs, "required": required,
            "outputs": outputs, "example": example, "requires": ["py:numpy"] if audio else []}


_FRAMES = {
    "fps": _enum(_FPS, "24", "画面帧率，帧号从 0 起。"),
    "length_frames": _number(1, 14400, text="总帧数，与 duration_s 二选一。最多 120 秒。", integer=True)}
_LENGTH = {**_FRAMES, "duration_s": _number(.05, 120, text="成品时长，秒。也可用 length_frames。")}
_MIX = {"seed": _number(0, 2147483647, 27, "可复现的变奏与音色种子", integer=True),
        "peak_dbfs": _number(-36, -1, -3, "峰值上限 dBFS，按样本计算")}
_RENDER = {**_MIX, "space": _number(0, 1, .48, "立体声空间感，0 为干声"),
           "stems": {"type": "boolean", "default": False, "description": "额外导出同起点的乐器分轨"}}
_SOURCE = {"src": {"type": "string", "format": "file", "minLength": 1, "maxLength": 2048,
                   "description": "工作区内 .mid 或 .midi 文件，SMF 0/1，PPQ 时间，最多 2 MiB"}}
_AUDIO = ["audio", "sheet", "duration_s", "samples", "sample_rate", "peak_dbfs", "rms_dbfs"]
_MUSIC = [*_AUDIO, "stems", "note_count"]
_NOTE = {"part": _enum(_PARTS), "beat": _number(0, 400, text="起始四分音符拍数，从 0 起"),
         "beats": _number(.01, 32, text="持续拍数"), "pitch": _number(0, 127, integer=True),
         "velocity": _number(1, 127, 84, integer=True)}
_FX = {"sound": _enum(_SOUNDS), "frame": _number(0, 14399, integer=True),
       "duration_s": _number(.025, 12, text="单个音效长度，默认随类别变化"),
       "gain_db": _number(-60, 12, 0), "semitones": _number(-12, 12, 0, "音高与噪声色彩"),
       "pan": _number(-1, 1, 0, "起点声像，-1 左、1 右"),
       "pan_end": _number(-1, 1, text="终点声像，省略则保持不动")}

SPECS = {
    "music.score": _spec(
        "创作原创影视片头、背景配乐或循环音乐，导出音频与分轨乐谱 / film score, stems and MIDI",
        ["作曲", "编曲", "生成音乐", "背景音乐", "片头曲", "节奏", "和声", "电影", "音轨",
         "BGM", "DAW", "WAV", "loop", "soundtrack", "compose"],
        {**_LENGTH, **_RENDER,
         "style": _enum(["cinematic", "felt", "pulse", "suspense"], "cinematic",
                        "宽幅弦乐、柔和琴键、律动电子或悬疑"),
         "form": _enum(["title", "underscore", "loop"], "title", "片头收束、对白下铺底或整小节循环"),
         "key": {"type": "string", "default": "D", "pattern": "^[A-G][#b]?$", "maxLength": 2},
         "mode": _enum(["major", "minor"], "minor"),
         "bpm": _number(40, 200, text="指定时固定速度，省略时按画面时长自动匹配整小节。默认时长 12 秒。"),
         "energy": _number(0, 1, .68, "编配密度与力度"),
         "melody": {"type": "boolean", "description": "启用主题声部。默认对白铺底关闭，其余开启。"},
         "chords": {"type": "array", "minItems": 1, "maxItems": 100,
                    "items": {"type": "string", "minLength": 1, "maxLength": 8},
                    "description": "手写和弦覆盖自动和声，每小节一个，循环使用。如 Dm9、Bbmaj7、Gm7、A7。"},
         "hits": {"type": "array", "minItems": 1, "maxItems": 64,
                  "items": _number(0, 14399, integer=True), "description": "按绝对帧添加重音和 MIDI 标记"}},
        [], [*_MUSIC, "midi", "bpm", "bar_count"],
        {"fps": "24", "length_frames": 288, "style": "cinematic", "seed": 27, "hits": [216], "stems": True}),
    "music.sequence": _spec(
        "按指定音符、力度和节拍制作多轨乐曲 / piano roll to MIDI and stereo WAV",
        ["自写旋律", "音符", "钢琴卷帘", "多轨", "节拍器", "编曲", "作曲", "MIDI", "DAW", "sequencer"],
        {**_LENGTH, **_RENDER, "bpm": _number(40, 200, 100),
         "events": _rows(_NOTE, ["part", "beat", "beats", "pitch"], 2048)},
        ["events"], [*_MUSIC, "midi", "bpm"],
        {"bpm": 96, "events": [{"part": "keys", "beat": 0, "beats": 2, "pitch": 62},
                               {"part": "motif", "beat": .75, "beats": .5, "pitch": 69},
                               {"part": "motif", "beat": 1.5, "beats": 1, "pitch": 76}]}),
    "music.sfx": _spec(
        "逐帧生成原创拟音、转场与界面提示音 / procedural Foley, UI sounds and transitions",
        ["音效", "做音效", "声音设计", "拟音", "转场音", "脚步声", "雨声", "翻页声", "点击声", "游戏",
         "短视频", "动画", "声音", "whoosh", "impact", "SFX", "sound design"],
        {**_LENGTH, **_MIX, "events": _rows(_FX, ["frame", "sound"], 256)},
        ["events"], [*_AUDIO, "event_count", "mix_gain_db"],
        {"fps": "24", "length_frames": 72, "events": [
            {"frame": 0, "sound": "whoosh", "pan": -.85, "pan_end": .7},
            {"frame": 12, "sound": "impact", "gain_db": -4},
            {"frame": 40, "sound": "confirm", "gain_db": -3}]}),
    "music.inspect": _spec(
        "检查本地 MIDI 音符、速度图、拍号和轨道 / inspect MIDI timing and instrumentation",
        ["读取MIDI", "乐谱", "音域", "速度", "节拍", "轨道", "tempo map", "SMF"],
        _SOURCE, ["src"], ["report", "format", "ppq", "tracks", "tempos", "meters", "note_count",
                           "duration_s", "unpaired"], {"src": "score.mid"}, audio=False),
    "music.analyze": _spec(
        "从 WAV 估计调性、节奏与剪辑卡点 / estimate musical key, BPM and video beat grid",
        ["节拍检测", "卡点剪辑", "调号", "节奏分析", "调性识别", "音乐分析", "和声", "tempo", "chroma", "WAV"],
        {"src": {"type": "string", "format": "file", "minLength": 1, "maxLength": 2048,
                 "description": "本地整数 PCM WAV，单声道或立体声，最多 120 秒"},
         "fps": _FRAMES["fps"], "min_bpm": _number(45, 185, 65), "max_bpm": _number(60, 220, 180)},
        ["src"], ["report", "duration_s", "bpm", "beat_count", "periodicity", "key_candidates"],
        {"src": "score.wav", "fps": "24", "min_bpm": 75, "max_bpm": 140}),
    "music.render_midi": _spec(
        "将本地 MIDI 转为可试听的立体声音频和分轨 / synthesize MIDI to WAV stems",
        ["乐谱转音频", "渲染", "试听", "音源", "MIDI转WAV", "SMF", "synthesizer"],
        {**_SOURCE, **_RENDER,
         "transpose": _number(-24, 24, 0, "移调半音数，不影响鼓组", integer=True),
         "tail_s": _number(0, 5, 0, "在乐谱时长之后保留的尾音秒数")},
        ["src"], _MUSIC, {"src": "score.mid", "stems": True}),
}


def _params(op, p):
    from aiwb.base import WorkError, input_schema, validate
    spec = SPECS[op]
    try:
        validate(p, input_schema(spec))
    except WorkError as error:
        raise ValueError(str(error)) from error
    return {**{k: v["default"] for k, v in spec["inputs"].items() if "default" in v}, **p}


def _out(ctx, name):
    path = ctx.out(name)
    if path.exists():
        raise ValueError("输出文件已存在，请使用新的运行目录")
    return path


def _save(ctx, filename, data):
    path = _out(ctx, filename)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    return str(path)


def _point(frame, p):
    return round(frame * _SR / Fraction(p["fps"]))


def _length(p, default, minimum=.025):
    if "length_frames" in p and "duration_s" in p:
        raise ValueError("请选择 length_frames 或 duration_s 指定时长")
    n = (_point(p["length_frames"], p) if "length_frames" in p else
         round(Fraction(str(p["duration_s"])) * _SR) if "duration_s" in p else default)
    if not minimum * _SR <= n <= _MAX:
        raise ValueError(f"总时长应在 {minimum} 到 120 秒之间")
    return n


def _pitch(name):
    return (_PITCH[name[0]] + name.count("#") - name.count("b")) % 12


def _chord(name):
    m = re.fullmatch(r"([A-G][#b]?)(.*)", name)
    if not m or m[2] not in _CHORDS:
        raise ValueError("和弦应使用 C、Dm、Bbmaj7、A7 等格式，支持的后缀为 " + " ".join(_CHORDS))
    return _pitch(m[1]), _CHORDS[m[2]]


def _voicing(root, intervals, previous):
    """Minimize movement in each voice while avoiding cramped lower intervals."""
    classes = sorted((root + i) % 12 for i in intervals)
    available = [n for n in range(47, 78) if n % 12 in classes]
    target = (52, 57, 62, 68)

    def cost(notes):
        motion = sum((a-b)**2 for a, b in zip(notes, previous or target))
        shape = sum((a-b)**2 for a, b in zip(notes, target))
        cramped = sum(max(0, 4-i-(b-a))**2 for i, (a, b) in enumerate(zip(notes, notes[1:])))
        return motion + .22*shape + 7*cramped

    return min((ch for ch in itertools.combinations(available, 4)
                if sorted(x % 12 for x in ch) == classes), key=cost)


def _harmony(p, bars, rng):
    if "chords" in p:
        source = p["chords"]
        for name in source:
            _chord(name)
        return [source[i % len(source)] for i in range(bars)]
    minor = p["mode"] == "minor"
    root = _pitch(p["key"])
    names = ("C Db D Eb E F Gb G Ab A Bb B" if "b" in p["key"] or minor else
             "C C# D D# E F F# G G# A A# B").split()
    offsets = (0, 2, 3, 5, 7, 8, 10) if minor else (0, 2, 4, 5, 7, 9, 11)
    quality = (("madd9", "m7b5", "maj7", "m7", "sus4", "maj7", "add9") if minor
               else ("add9", "m7", "m7", "maj7", "sus4", "m7", "m7b5"))
    plans = (((0, 5, 2, 6, 3, 5, 6, 4), (0, 3, 5, 6, 0, 2, 3, 4)) if minor else
             ((0, 4, 5, 3, 1, 5, 3, 4), (0, 3, 5, 4, 0, 2, 1, 4)))
    plan = rng.choice(plans)
    if p["style"] == "suspense":
        plan = (0, 1, 0, 3, 5, 3, 1, 4)
    result = []
    for i in range(bars):
        degree = plan[i % len(plan)]
        if p["form"] == "title":
            if i == bars-1:
                degree = 0
            elif i == bars-2 and bars >= 4:
                degree = 4
        name = p["key"] if degree == 0 else names[(root + offsets[degree]) % 12]
        result.append(name + quality[degree])
    return result


def _note(part, start, end, pitch, velocity):
    return {"part": part, "sample": start, "end_sample": end, "pitch": pitch,
            "velocity": min(127, max(1, round(velocity)))}


def _compose(p, n):
    """Compose one 4/4 phrase, with space for a final chord or a continuous turn-around."""
    rng = random.Random(p["seed"])
    style, form, energy = p["style"], p["form"], p["energy"]
    tempo = {"cinematic": 88, "felt": 76, "pulse": 116, "suspense": 83}[style]
    if "bpm" in p:
        bpm = p["bpm"]
        beats = n * bpm / (60 * _SR)
        if form == "loop" and abs(beats - 4*round(beats/4)) * 60 * _SR / bpm > .501:
            raise ValueError("循环需要整小节。请省略 bpm 自动配速，或改用整小节的时长。")
        bars = max(1, math.ceil((beats - .00005) / 4))
    else:
        ideal = n * tempo / (_SR*240)
        phrase = len(p["chords"]) if "chords" in p else 4
        # A ratio error treats double and half tempo equally. Prefer complete
        # harmonic phrases when a small tempo adjustment makes that possible.
        bars = min(range(1, int(200*n/(_SR*240))+1),
                   key=lambda k: abs(math.log(k/ideal)) + (.20 if k % phrase else 0))
        beats = 4*bars
        bpm = beats * 60 * _SR / n
    period = n / beats
    names = _harmony(p, bars, rng)
    last_voicing, last_pitch = None, 72
    notes, chart, hits = [], [], []
    melodic = p.get("melody", form != "underscore")
    shape = rng.choice([(0, 4, 2, -1), (0, 2, 7, 4), (0, -3, 2, 5), (0, 7, 5, 2)])
    arpeggio = rng.choice([(0, 2, 1, 3, 2, 1, 3, 2), (1, 2, 3, 1, 2, 0, 2, 3)])

    for i, name in enumerate(names):
        root, intervals = _chord(name)
        voicing = _voicing(root, intervals, last_voicing)
        last_voicing = voicing
        chart.append({"bar": i + 1, "sample": round(i*4*period), "chord": name, "voicing": list(voicing)})
        final = form == "title" and i == bars - 1
        progress = i / max(1, bars - 1)
        arc = (.78 + .30*math.sin(progress*math.pi*.83)) if form == "title" else .91
        level = arc * (.69 + .43*energy)

        def play(part, beat, duration, pitch, velocity, jitter=0):
            start = round((4*i + beat)*period + rng.uniform(0, jitter)*_SR)
            finish = min(n, start + round(duration*period))
            if finish - start >= .012*_SR:
                notes.append(_note(part, start, finish, pitch, velocity * level + rng.uniform(-3.5, 3.5)))

        for k, pitch in enumerate(voicing):
            volume = 42 if style == "felt" else 68 if style == "cinematic" else 53
            play("strings", 0, 2.72 if final else 3.93, pitch, volume - 1.5*k, .014)
        bass = 32 + ((root - 32) % 12)
        if style == "pulse" and not final:
            for b in (0, 1.5, 2.5, 3.5):
                play("bass", b, .41 if b else 1.21, bass + (12 if b == 2.5 else 0), 91 if b == 0 else 71)
        else:
            play("bass", 0, 2.55 if final else 3.73, bass, 66 if style == "felt" else 79)

        if final:
            for j, pitch in enumerate(voicing):
                play("keys", .065*j, 2.4, pitch, 85-j*2, .003)
        else:
            pattern = ((0, 3, 6) if style == "suspense" else (0, 2, 4, 6) if energy < .35
                       else (0, 1, 2, 3, 4, 5, 6, 7) if style == "pulse" or energy > .8
                       else (0, 1, 2, 4, 5, 7))
            for j in pattern:
                pitch = voicing[arpeggio[(j + 2*(i % 2)) % 8]]
                play("keys", .5*j, .39 if style == "pulse" else .83, pitch,
                     (82 if j in (0, 4) else 65) + (9 if style == "felt" else 0), .009)

        if melodic and (form != "underscore" or i % 2 == 0):
            pcs = {(root + interval) % 12 for interval in intervals}
            choices = [k for k in range(65, 86) if k % 12 in pcs]
            anchor = 72 + (3 if i % 4 in (1, 2) else 0)
            if final:
                top = min((k for k in choices if k % 12 == root), key=lambda k: abs(k-last_pitch))
                play("motif", 0, 2.6, top, 91)
            else:
                rhythm = ((.5, .84), (1.5, .40), (2, 1.12), (3.5, .35))
                if i % 2 == 1:
                    rhythm = ((0, 1.42), (1.75, .52), (2.5, .9))
                if style in ("suspense", "felt") or energy < .4:
                    rhythm = rhythm[::2]
                for k, (b, duration) in enumerate(rhythm):
                    goal = anchor + (shape[k] if i % 2 == 0 else -shape[k])
                    pitch = min(choices, key=lambda x: abs(x-goal) + .34*abs(x-last_pitch)
                                + (2.1 if x == last_pitch else 0))
                    play("motif", b, duration, pitch, 92 if k == 0 else 80, .006)
                    last_pitch = pitch

        if style != "felt" or energy > .75:
            play("drums", 0, .58, 36, 78 if style == "pulse" else 65)
            if final and style == "cinematic" and energy >= .45:
                play("drums", 0, 1.8, 49, 57)
            if not final and energy > .27:
                if style == "pulse":
                    for b in (1, 2, 3):
                        play("drums", b, .39, 36, 72)
                        if b != 2:
                            play("drums", b, .28, 38, 57, .007)
                for b in ((.5, 1.5, 2.5, 3.5) if style in ("pulse", "suspense") else (1.5, 3.5)):
                    play("drums", b, .15, 42, 53 if style == "pulse" else 36, .007)

    for frame in sorted(p.get("hits", [])):
        start = _point(frame, p)
        if start >= n or (hits and hits[-1]["frame"] == frame):
            raise ValueError("重音帧号必须唯一且位于画面内")
        hits.append({"frame": frame, "sample": start})
        notes.append(_note("drums", start, min(n, start + round(.8*_SR)), 41, 117))
    return notes, bpm, chart, hits


def _sequence(p):
    step = 60 * _SR / p["bpm"]
    notes = [_note(e["part"], round(e["beat"]*step), round((e["beat"]+e["beats"])*step),
                   e["pitch"], e.get("velocity", 84)) for e in p["events"]]
    n = _length(p, max(e["end_sample"] for e in notes) + round(.75*_SR))
    if any(e["end_sample"] > n for e in notes):
        raise ValueError("音符超出总时长，请延长画面或缩短音符")
    return notes, n


def _ordered(notes, strict):
    notes.sort(key=lambda e: (e["sample"], e["part"], e["pitch"]))
    previous = {}
    for note in notes:
        key = note["part"], note["pitch"]
        prev = previous.get(key)
        if prev and prev["end_sample"] > note["sample"]:
            if strict:
                raise ValueError("同声部同音高的音符不可重叠")
            prev["end_sample"] = note["sample"]
        previous[key] = note
    return notes


# Standard MIDI File writer and bounded passive reader. No playback device, live
# MIDI port, external program, embedded command, or SysEx payload is invoked.
def _vlq(value):
    if not 0 <= value <= 0x0fffffff:
        raise ValueError("MIDI 时间间隔越界")
    buf = [value & 127]
    while value > 127:
        value >>= 7
        buf.append((value & 127) | 128)
    return bytes(reversed(buf))


def _meta(kind, payload):
    return bytes([255, kind]) + _vlq(len(payload)) + payload


def _midi_track(name, events, end):
    body = bytearray(b"\x00" + _meta(3, name.encode("ascii")))
    now = 0
    for tick, priority, event in sorted(events):
        body.extend(_vlq(tick - now))
        body.extend(event)
        now = tick
    body.extend(_vlq(end-now))
    body.extend(b"\xff\x2f\x00")
    return struct.pack(">4sI", b"MTrk", len(body)) + body


def _write_midi(ctx, name, notes, bpm, n, bars=(), hits=()):
    units = _PPQ * bpm / (60*_SR)
    end = max(1, round(n * units))
    tempo = round(60000000 / bpm)
    control = [(0, 0, _meta(81, tempo.to_bytes(3, "big"))), (0, 1, _meta(88, b"\x04\x02\x18\x08"))]
    for bar in bars:
        label = f"{bar['bar']:02d} {bar['chord']}"
        control.append((round(bar["sample"] * units), 2, _meta(6, label.encode("ascii"))))
    for hit in hits:
        label = f"Hit frame {hit['frame']}"
        control.append((round(hit["sample"] * units), 3, _meta(6, label.encode("ascii"))))
    tracks = [_midi_track("Conductor", control, end)]
    for part, (channel, program, _) in _PARTS.items():
        group = [e for e in notes if e["part"] == part]
        if not group:
            continue
        records = [(0, 0, bytes([192+channel, program]))] if channel != 9 else []
        for e in group:
            start = min(end-1, round(e["sample"] * units))
            stop = max(start+1, round(e["end_sample"] * units))
            records.append((start, 2, bytes([144+channel, e["pitch"], e["velocity"]])))
            records.append((stop, 1, bytes([128+channel, e["pitch"], 0])))
        tracks.append(_midi_track(part.title(), records, end))
    path = _out(ctx, name + ".mid")
    path.write_bytes(struct.pack(">4sIHHH", b"MThd", 6, 1, len(tracks), _PPQ) + b"".join(tracks))
    return str(path)


class _Reader:
    def __init__(self, data):
        self.data = data
        self.i = 0

    def take(self, size):
        j = self.i
        self.i += size
        if self.i > len(self.data):
            raise ValueError("MIDI 数据被截断")
        return self.data[j:self.i]

    def byte(self):
        return self.take(1)[0]

    def vlq(self):
        v = 0
        for _ in range(4):
            c = self.byte()
            v = v * 128 + (c & 127)
            if c < 128:
                return v
        raise ValueError("MIDI 变长整数超过 4 字节")

    def chunk(self):
        name, length = struct.unpack(">4sI", self.take(8))
        return name, self.take(length)

    def events(self):
        tick = status = 0
        while self.i < len(self.data):
            tick += self.vlq()
            b = self.byte()
            if b in (240, 247, 255):
                status = 0
                kind = self.byte() if b == 255 else -1
                data = self.take(self.vlq())
                yield tick, b, kind, data
                if kind == 47:
                    if data or self.i != len(self.data):
                        raise ValueError("MIDI 轨道结束标记错误")
                    return
                continue
            if b >= 128:
                status = b
                b = self.byte()
            if not 128 <= status < 240:
                raise ValueError("MIDI 状态字节无效")
            value = 0 if status >> 4 in (12, 13) else self.byte()
            if b >= 128 or value >= 128:
                raise ValueError("MIDI 数据字节越界")
            yield tick, status, b, value
        raise ValueError("MIDI 轨道缺少结束标记")


def _inspect(path):
    if path.suffix.lower() not in (".mid", ".midi"):
        raise ValueError("仅支持本地 .mid / .midi 文件")
    with path.open("rb") as src:
        raw = src.read(2*1024*1024 + 1)
    if len(raw) > 2*1024*1024:
        raise ValueError("MIDI 文件超过 2 MiB")
    reader = _Reader(raw)
    tag, header = reader.chunk()
    if tag != b"MThd" or len(header) < 6:
        raise ValueError("MIDI 文件头无效")
    fmt, count, ppq = struct.unpack(">HHH", header[:6])
    if fmt not in (0, 1) or not 1 <= count <= 64 or (fmt == 0 and count != 1) or not 0 < ppq < 32768:
        raise ValueError("支持 SMF 0/1、1 到 64 轨、PPQ 时间。暂不支持 SMPTE 时间。")
    tracks, notes, tempo, meters, markers = [], [], {0: 500000}, [], []
    unpaired = total = note_ons = end_tick = chunks = 0
    while reader.i < len(raw):
        ident, block = reader.chunk()
        chunks += 1
        if chunks > 128:
            raise ValueError("MIDI 数据块过多")
        if ident != b"MTrk":
            continue
        index = len(tracks)
        if index >= count:
            raise ValueError("实际 MIDI 轨数超过文件头声明")
        name = ""
        active = collections.defaultdict(collections.deque)
        patch = [0]*16
        pitches, channels, programs = [], set(), set()
        for tick, status, key, value in _Reader(block).events():
            total += 1
            if total > 65536 or tick > 0x7fffffff or len(tempo)+len(meters)+len(markers) > 2048:
                raise ValueError("MIDI 时间跨度或事件数量超过上限")
            if status == 255:
                if key == 81:
                    if len(value) != 3 or value == b"\0\0\0":
                        raise ValueError("MIDI 速度无效")
                    tempo[tick] = int.from_bytes(value, "big")
                elif key == 88:
                    if len(value) != 4 or not value[0] or value[1] > 7:
                        raise ValueError("MIDI 拍号无效")
                    meters.append({"tick": tick, "numerator": value[0], "denominator": 1 << value[1]})
                elif key in (3, 6):
                    title = "".join(c for c in value[:192].decode("utf-8", "replace") if c.isprintable())
                    if key == 3:
                        name = title
                    else:
                        markers.append({"tick": tick, "text": title})
                continue
            if status >= 240:
                continue
            kind, channel = divmod(status, 16)
            if kind == 12:
                patch[channel] = key
            elif kind == 9 and value:
                note_ons += 1
                if note_ons > 8192:
                    raise ValueError("MIDI 音符超过 8192 个")
                active[channel, key].append((tick, value, patch[channel]))
            elif kind in (8, 9):
                queue = active[channel, key]
                if not queue:
                    unpaired += 1
                    continue
                start, velocity, program = queue.popleft()
                channels.add(channel+1)
                programs.add(program)
                pitches.append(key)
                notes.append({"track": index, "channel": channel+1, "program": program,
                              "pitch": key, "velocity": velocity, "tick": start, "end_tick": tick})
        unpaired += sum(map(len, active.values()))
        end_tick = max(end_tick, tick)
        tracks.append({"index": index, "name": name, "channels": sorted(channels),
                       "programs": sorted(programs), "note_count": len(pitches), "end_tick": tick,
                       "pitch_range": [min(pitches), max(pitches)] if pitches else []})
    if len(tracks) != count:
        raise ValueError("MIDI 轨数与文件头不符")

    # Accumulate integer tick-microseconds once, then use binary search for
    # all material, even if the tempo track appeared after the note tracks.
    points = sorted(tempo)
    sums = [0]
    for a, b in zip(points, points[1:]):
        sums.append(sums[-1] + (b-a)*tempo[a])

    def seconds(tick):
        k = bisect.bisect_right(points, tick)-1
        return (sums[k] + (tick-points[k])*tempo[points[k]]) / (ppq * 1000000)

    tempos = [{"tick": t, "time_s": seconds(t), "bpm": 60000000/tempo[t]} for t in points]
    for group in (meters, markers, notes):
        group.sort(key=lambda row: row["tick"])
        for row in group:
            row["time_s"] = seconds(row["tick"])
    for note in notes:
        note["duration_s"] = seconds(note["end_tick"]) - note["time_s"]
    return {"format": fmt, "ppq": ppq, "tracks": tracks, "tempos": tempos, "meters": meters,
            "markers": markers, "duration_s": seconds(end_tick), "note_count": len(notes),
            "notes": notes, "unpaired": unpaired}


def _from_midi(info, p):
    n = _length({}, round((info["duration_s"] + p["tail_s"]) * _SR))
    if info["unpaired"]:
        raise ValueError("存在未配对的 MIDI 音符，请先修复乐谱")
    notes = []
    for row in info["notes"]:
        prog, pitch = row["program"], row["pitch"]
        if row["channel"] == 10:
            part = "drums"
        else:
            part = ("bass" if 32 <= prog <= 39 else "strings" if 40 <= prog <= 55 or 88 <= prog <= 95
                    else "motif" if 8 <= prog <= 15 or 56 <= prog <= 87 else "keys")
            pitch += p["transpose"]
        if not 0 <= pitch <= 127:
            raise ValueError("移调后的音高超出 MIDI 范围")
        start = round(row["time_s"] * _SR)
        end = round((row["time_s"] + row["duration_s"]) * _SR)
        if end <= start:
            raise ValueError("存在时长不足一个采样点的音符")
        notes.append(_note(part, start, end, pitch, row["velocity"]))
    return notes, n


# Stereo synthesis. Every source is constructed from oscillators or seeded
# noise. Work at full sample rate, including all envelopes and pan automation.
def _edge(x, attack, release):
    import numpy as np
    for data, seconds in ((x, attack), (x[::-1], release)):
        n = max(2, min(len(x), round(seconds * _SR)))
        w = np.sin(np.linspace(0, math.pi/2, n)) ** 2
        data[:n] *= w if x.ndim == 1 else w[:, None]
    return x


def _band(rng, count, lo, hi):
    """Colored noise by shaping the amplitudes of random Fourier components."""
    import numpy as np
    size = 1 << (count-1).bit_length()
    hz = np.fft.rfftfreq(size, 1/_SR)
    spectrum = rng.standard_normal(len(hz)) + 1j*rng.standard_normal(len(hz))
    spectrum *= (1-np.exp(-(hz/lo)**2)) * np.exp(-(hz/min(hi, 16000))**2)
    signal = np.fft.irfft(spectrum, n=size)[:count]
    return signal / max(1.e-9, float(np.std(signal)))


def _pan(signal, a, b=None):
    import numpy as np
    pos = a if b is None or b == a else np.linspace(a, b, len(signal))
    theta = (pos+1)*(math.pi/4)
    return np.column_stack((np.cos(theta)*signal, np.sin(theta)*signal)).astype(np.float32)


def _drum(midi, rng):
    import numpy as np
    if midi in (49, 52, 55, 57):
        t = np.arange(round(1.72*_SR))/_SR
        x = .31*_band(rng, len(t), 2400, 11900)*np.exp(-3.2*t)
        x += .16*_band(rng, len(t), 850, 6200)*np.exp(-5*t)
        return _edge(x, .012, .15)
    if midi in (35, 36, 41, 43, 45, 47, 48, 50):
        accent = midi == 41
        f0 = 45 if accent else 54 if midi in (35, 36) else 75 * 2**((midi-43)/12)
        t = np.arange(round((1.15 if accent else .58)*_SR))/_SR
        phase = math.tau*(f0*t + 2.9*(1-np.exp(-51*t)))
        x = np.sin(phase) + .26*np.sin(phase*2.007)*np.exp(-12*t)
        x = np.tanh(1.35*x) * np.exp(-t*(4.2 if accent else 8.7))
        if accent:
            x += .24*_band(rng, len(t), 100, 1100)*np.exp(-6*t)
            x += .29*np.sin(math.tau*78*t)*np.exp(-5*t)
        return _edge(x, .0024, .06)
    if midi in (37, 38, 39, 40):
        t = np.arange(round(.33*_SR))/_SR
        x = .49*np.sin(math.tau*178*t)*np.exp(-22*t)
        x += .37*_band(rng, len(t), 1200, 6100)*np.exp(-16*t)
        return _edge(x, .001, .035)
    t = np.arange(round((.136 if midi in (42, 44) else .49)*_SR))/_SR
    x = .28*_band(rng, len(t), 5500, 11300)*np.exp(-6*t/t[-1])
    return _edge(x, .001, .035)


def _instrument(e, rng, style):
    import numpy as np
    part, pitch = e["part"], e["pitch"]
    velocity = e["velocity"]/100
    if part == "drums":
        x = _drum(pitch, rng)
        pan = 0 if pitch < 42 else .31
    else:
        held = e["end_sample"] - e["sample"]
        decay = {"keys": .68, "bass": .21, "strings": .52, "motif": 1.04}[part]
        length = held + round(decay*_SR)
        t = np.arange(length)/_SR
        hz = 440 * 2**((pitch-69)/12)
        phase = math.tau*hz*t
        pan = rng.uniform(-.1, .1)
        if part == "strings":
            # Independent vibrato and small pitch differences between desks.
            phase += .024*(hz/220)*np.sin(math.tau*rng.uniform(4.2, 5.3)*t + rng.uniform(0, 6))
            x = np.zeros_like(t)
            for ratio, level in ((.9964, .26), (1, .52), (1.0033, .26),
                                 (1.997, .19), (2.004, .21), (3.001, .16), (4.001, .089),
                                 (5, .063), (6.99, .045), (9.01, .031), (11, .019)):
                if hz * ratio < 18800:
                    x += level*np.sin(phase*ratio + rng.uniform(0, 6))
            x *= .82 + .18*np.sin(math.pi*t/t[-1])
            pan += .43 if pitch % 3 == 0 else -.39 if pitch % 3 == 1 else .05
            attack = min(.24, .42*held/_SR)
        elif part == "bass":
            phase += .28*(1 - np.exp(-35*t))
            x = np.sin(phase)
            if hz < 9000:
                x += (.20+.18*np.exp(-6*t))*np.sin(2*phase)
            if hz < 6000:
                x += .105*np.sin(3*phase)
            x *= .57 + .43*np.exp(-t*2.9)
            pan, attack = 0, .012
        else:
            # A struck tine or a soft hammer. Higher partials decay sooner.
            melodic = part == "motif"
            bright = .78 if style == "felt" else 1.14 if style == "pulse" else 1
            bright *= .65 + .37*velocity
            x = (.84*np.sin(phase) + .16*np.sin(phase*1.0014))*np.exp(-t*(1.08 if melodic else 1.59))
            partials = ((2.001, .35, 2.2), (3.005, .18, 3.3), (4.008, .13, 5.9),
                        (5.013, .063, 8), (6.022, .057, 11), (8.02, .045, 11), (10.04, .032, 13))
            for ratio, gain, speed in partials:
                if hz*ratio < 18000:
                    x += gain*bright*np.sin(phase*ratio)*np.exp(-speed*t)
            if melodic and hz*5.41 < 18000:
                x += .076*bright*np.sin(phase*5.41)*np.exp(-7*t)
            if not melodic:
                count = min(len(t), round(.052*_SR))
                x[:count] += .038*_band(rng, count, 470, 2500)*np.exp(-82*t[:count])
            pan += .09 if melodic else max(-.42, min(.27, (pitch-65)*.026))
            attack = .005 if melodic else .0031
        _edge(x, attack, decay)
    return _pan(x * (_PARTS[part][2] * velocity**1.35), pan)


def _place(dst, source, offset, wrap):
    while len(source):
        take = min(len(source), len(dst)-offset)
        dst[offset:offset+take] += source[:take]
        if not wrap:
            break
        source = source[take:]
        offset = 0


def _room(dry, part, space, loop):
    """Diffuse short stereo tail via FFT overlap-add, with optional circular wrap."""
    import numpy as np
    if not space:
        return dry
    amount = space * {"keys": .54, "bass": .075, "strings": .63, "motif": .65, "drums": .19}[part]
    rng = np.random.default_rng(9821)
    block = 32768
    t = np.arange(block)/_SR
    wet = np.zeros_like(dry)
    impulse = np.zeros((block, 2))
    for ch in range(2):
        tail = _band(rng, block, 180, 5400)
        tail *= np.exp(-9.8*t)*np.clip((t-.025)/.042, 0, 1)
        tail *= .62 / np.sqrt(np.sum(tail**2))
        for k, at in enumerate((.019, .034, .049, .082, .137)):
            tail[round((at + rng.uniform(-.005, .005))*_SR)] += (.37-.05*k)*(-1)**(k+ch)
        impulse[:, ch] = tail
    filt = np.fft.rfft(impulse, n=2*block, axis=0)
    for start in range(0, len(dry), block):
        segment = dry[start:start+block]
        send = .64*segment + .36*segment[:, ::-1]
        data = np.fft.rfft(send, n=2*block, axis=0)*filt
        tail = np.fft.irfft(data, n=2*block, axis=0)
        _place(wet, tail[:len(segment)+block-1], start, loop)
    dry += amount*wet
    return dry


def _peak(x):
    return max(float(x.max()), -float(x.min()))


def _pcm(ctx, name, samples, gain):
    """Packed little-endian stereo PCM24. Quantize only at the deliverable boundary."""
    import numpy as np
    path = _out(ctx, name + ".wav")
    with wave.open(str(path), "wb") as file:
        file.setparams((2, 3, _SR, 0, "NONE", "not compressed"))
        for i in range(0, len(samples), 65536):
            a = samples[i:i+65536].astype(np.float64)
            pcm = np.rint(a*(8388608*gain)).astype("<i4")
            file.writeframesraw(pcm.view(np.uint8).reshape((-1, 4))[:, :3].tobytes())
    return str(path)


def _db(x):
    return round(20*math.log10(x), 4) if x > 0 else None


def _deliver(ctx, name, mix, p, sheet, stems=None):
    import numpy as np
    peak = _peak(mix)
    if not math.isfinite(peak) or peak < 1e-9:
        raise ValueError("成品无可用音频")
    limit = 10**(p["peak_dbfs"]/20)
    gain = limit/max([peak] + [_peak(x) for x in (stems or {}).values()])
    if stems is None:
        gain = min(1, gain)
    rms = math.sqrt(float(np.mean(mix*mix, dtype=np.float64)))
    info = {"duration_s": len(mix)/_SR, "samples": len(mix), "sample_rate": _SR,
            "peak_dbfs": _db(peak*gain), "rms_dbfs": _db(rms*gain), "mix_gain_db": _db(gain),
            "channels": 2, "bit_depth": 24}
    result = {"audio": _pcm(ctx, name, mix, gain), **info}
    if stems is not None:
        result["stems"] = ({part: _pcm(ctx, part, data, gain) for part, data in stems.items()}
                           if p["stems"] else {})
    result["sheet"] = _save(ctx, name + ".json", {**sheet, **info})
    return result


def _render(ctx, name, p, n, notes, sheet):
    import numpy as np
    if not 1 <= len(notes) <= 4096:
        raise ValueError("一次渲染需要 1 到 4096 个音符")
    lengths = [e["end_sample"] - e["sample"] for e in notes]
    if max(lengths) > 16*_SR or sum(lengths) > 1200*_SR:
        raise ValueError("单音最长 16 秒，所有音符时长之和最多 1200 秒")
    loop = p.get("form") == "loop"
    mix = np.zeros((n, 2), np.float32)
    stems = {}
    for i, part in enumerate(_PARTS):
        group = [e for e in notes if e["part"] == part]
        if not group:
            continue
        rng = np.random.default_rng(p["seed"] + 211*i)
        bus = np.zeros_like(mix)
        for e in group:
            audio = _instrument(e, rng, p.get("style", "cinematic"))
            _place(bus, audio, e["sample"], loop)
        _room(bus, part, p["space"], loop)
        if not loop:
            _edge(bus, .004, min(.68 if name == "score" else .07, .15*n/_SR))
        stems[part] = bus
        mix += bus
    return {**_deliver(ctx, name, mix, p, {**sheet, "notes": notes}, stems), "note_count": len(notes)}


def _effect(kind, count, pitch, rng):
    import numpy as np
    t = np.arange(count)/_SR
    u = t/t[-1]
    phase = t * pitch * math.tau

    def band(low, high):
        return _band(rng, count, low*pitch, high*pitch)

    def burst(center, width):
        return np.exp(-((u-center)/width)**2)

    if kind == "whoosh":
        x = .89*band(95, 680)*burst(.57, .26) + .49*band(700, 4200)*burst(.49, .175)
        x += .18*band(3600, 9600)*burst(.43, .16)
        x += .49*np.sin(phase*(205-93*u))*burst(.55, .235)
    elif kind == "riser":
        x = .44*band(180, 1000) + u*band(1000, 5800)*.29
        x += .24*np.sin(phase*(82+115*u*u)) + .11*np.sin(phase*(164.5+232*u*u))
        x *= u**1.8 * np.clip((1-u)/.06, 0, 1)
    elif kind == "impact":
        x = 1.2*np.sin(phase*46+19*(1-np.exp(-55*t)))*np.exp(-4.8*u)
        x += .56*np.sin(phase*78.4)*np.exp(-8*u)
        x += .34*band(70, 420)*np.exp(-4*u) + .36*band(850, 7000)*np.exp(-33*u)
        x = np.tanh(1.45*x)
    elif kind in ("click", "knock"):
        f0 = (1350 if kind == "click" else 183)*rng.uniform(.94, 1.06)
        x = sum(np.sin(phase*f0*r)*a*np.exp(-d*u)
                for r, a, d in ((1, 1, 7), (1.67, .57, 11), (2.94, .29, 14)))
        x += .32*band(870, 7100)*np.exp(-25*u)
    elif kind in ("chime", "confirm", "error"):
        tones = {"chime": [(0, 523.25), (.12, 783.99), (.22, 1318.51), (.31, 1567.98)],
                 "confirm": [(0, 659.255), (.21, 987.767)], "error": [(0, 415.3), (.34, 311.13)]}
        x = np.zeros(count)
        for offset, hz in tones[kind]:
            z = np.maximum(u-offset, 0)
            phi = math.tau*hz*pitch*z*t[-1]
            voice = np.sin(phi) + .21*np.sin(2.001*phi)*np.exp(-10*z)
            if kind == "error":
                voice += .24*np.sin(3*phi)
            x += voice * (1-np.exp(-220*z))*np.exp(-z*(4.6 if kind == "chime" else 6.3))
    elif kind == "footstep":
        # Heel contact, delayed sole, and a little gritty high-frequency drag.
        x = (band(70, 360)*.6 + .6*np.sin(phase*101))*burst(.12, .095)
        x += band(115, 730)*.49*burst(.44, .127)
        x += band(1300, 7100)*.14*(burst(.21, .18)+burst(.52, .19))
    elif kind == "page":
        x = band(730, 7200)*(.39*burst(.22, .12)+.57*burst(.66, .17))
        x += .56*band(220, 1350)*burst(.48, .18) + .44*band(170, 1950)*burst(.82, .038)
        x *= .85 + .15*np.sin(phase*(22+37*u))
    else:  # rain bed with tiny resonant drops
        x = .41*band(490, 4800) + .19*band(60, 620) + .16*band(4500, 9900)
        for _ in range(round(83*t[-1])):
            j = int(rng.integers(0, count))
            h = t[:min(count-j, 1400)]
            f = rng.uniform(900, 4200)*pitch
            x[j:j+len(h)] += rng.uniform(.16, .8)*np.sin(math.tau*f*h*(1+5*h))*np.exp(-164*h)
    attack = .0012 if kind in ("click", "knock", "impact") else .007
    _edge(x, attack, .052 if kind != "rain" else .14)
    return x * (.62/max(_peak(x), 1.e-8))


def _sfx(p, ctx):
    import numpy as np
    events = []
    for event in p["events"]:
        count = round(_SR * event.get("duration_s", _SOUNDS[event["sound"]]))
        events.append({**event, "sample": _point(event["frame"], p), "samples": count})
    if sum(e["samples"] for e in events) > 240*_SR:
        raise ValueError("音效的累计合成时长最多 240 秒")
    n = _length(p, max(e["sample"]+e["samples"] for e in events))
    if any(e["sample"] >= n for e in events):
        raise ValueError("音效起始帧超出画面")
    mix = np.zeros((n, 2), np.float32)
    for i, e in enumerate(events):
        start = e["sample"]
        rng = np.random.default_rng(p["seed"] + 7919*i)
        x = _effect(e["sound"], e["samples"], 2**(e.get("semitones", 0)/12), rng)
        e["trimmed"] = start+len(x) > n
        if e["trimmed"]:
            x = x[:n-start]
            if len(x) < 2:
                raise ValueError("音效起点太靠近片尾")
            _edge(x, .001, .012)
        e["end_sample"] = start + len(x)
        x *= 10**(e.get("gain_db", 0)/20)
        mix[start:start+len(x)] += _pan(x, e.get("pan", 0), e.get("pan_end"))
    sheet = {"fps": p["fps"], "seed": p["seed"], "events": events}
    return {**_deliver(ctx, "sfx", mix, p, sheet), "event_count": len(events)}


def _read_wav(path):
    import numpy as np
    if path.suffix.lower() != ".wav" or path.stat().st_size > 96*1024*1024:
        raise ValueError("请使用最多 96 MiB 的本地 PCM WAV")
    try:
        with wave.open(str(path), "rb") as src:
            channels, width, rate, n = src.getparams()[:4]
            if (channels not in (1, 2) or width not in (2, 3, 4) or
                    not 8000 <= rate <= 96000 or not .1*rate <= n <= 120*rate):
                raise ValueError("仅支持 0.1 到 120 秒、8 到 96 kHz、16/24/32 位单声道或立体声 PCM")
            mono = np.empty(n, np.float32)
            for offset in range(0, n, 65536):
                size = min(65536, n-offset)
                raw = src.readframes(size)
                if len(raw) != size*channels*width:
                    raise ValueError("WAV 音频数据被截断")
                if width == 3:
                    a = np.frombuffer(raw, np.uint8).reshape((-1, 3)).astype(np.int32)
                    samples = ((a[:, 2] << 24) | (a[:, 1] << 16) | (a[:, 0] << 8)) >> 8
                else:
                    samples = np.frombuffer(raw, "<i2" if width == 2 else "<i4")
                mono[offset:offset+size] = samples.reshape((-1, channels)).mean(axis=1) / 2**(8*width-1)
            # wave rounds the data size down to whole frames. A partial frame
            # inside the data chunk is invalid; RIFF padding lies outside it.
            if src.readframes(1):
                raise ValueError("WAV 音频数据末尾存在不完整的采样帧")
    except (wave.Error, EOFError, struct.error, RuntimeError) as exc:
        raise ValueError("无法读取 WAV，请先用 sound.extract 转为整数 PCM") from exc
    return mono, rate


def _tonality(audio, rate):
    """Pool tuning-weighted spectral peaks, then rank movable scale templates."""
    import numpy as np
    size = min(len(audio), round(.186*rate))
    fft_size = 1 << (size*2-1).bit_length()
    window = np.hanning(size)
    chroma = np.zeros(12)
    for start in range(0, len(audio)-size+1, size//2):
        mag = np.abs(np.fft.rfft(audio[start:start+size]*window, n=fft_size))
        if mag.max() < size*1e-5:
            continue
        k = np.flatnonzero((mag[1:-1] > mag[:-2]) & (mag[1:-1] >= mag[2:])
                           & (mag[1:-1] >= .07*mag.max())) + 1
        k = k[(k >= 52*fft_size/rate) & (k <= 2300*fft_size/rate)]
        if not len(k):
            continue
        delta = .5*(mag[k-1]-mag[k+1]) / (mag[k-1]+mag[k+1]-2*mag[k])
        tone = 69 + 12*np.log2((k+delta)*rate/(440*fft_size))
        pcs = np.rint(tone).astype(int)
        weights = mag[k]**.85 * np.cos(math.pi*(tone-pcs))**2
        chroma += np.bincount(pcs % 12, weights, minlength=12)
    if not chroma.sum():
        return [], chroma.tolist()
    chroma /= chroma.sum()
    data = chroma.round(5).tolist()
    if np.sum(chroma > .065) < 3 or chroma.std() < .027:
        return [], data
    candidates = []
    for mode, scale in (("major", (0, 2, 4, 5, 7, 9, 11)), ("minor", (0, 2, 3, 5, 7, 8, 10))):
        template = np.zeros(12)
        template[list(scale)] = [1, .32, .70, .42, .74, .34, .27]
        for root, key in enumerate("C C# D Eb E F F# G Ab A Bb B".split()):
            similarity = float(np.corrcoef(chroma, np.roll(template, root))[0, 1])
            candidates.append({"key": key, "mode": mode, "correlation": round(similarity, 4)})
    candidates.sort(key=lambda row: -row["correlation"])
    return (candidates[:3] if candidates[0]["correlation"] >= .45 else []), data


def _rhythm(audio, rate, p):
    """Positive spectral flux, normalized autocorrelation, and constant-tempo phase fit."""
    import numpy as np
    hop = round(rate/100)
    size = 4*hop
    padded = np.pad(audio, 2*hop)
    frames = np.lib.stride_tricks.sliding_window_view(padded, size)[::hop]
    window = np.hanning(size)
    previous = np.zeros(size//2+1)
    flux = np.zeros(len(frames))
    bass = np.zeros(len(frames))
    for i in range(0, len(frames), 128):
        spect = np.sqrt(np.abs(np.fft.rfft(frames[i:i+128]*window, axis=1)))
        diff = np.diff(spect, axis=0, prepend=previous[None, :])
        flux[i:i+len(spect)] = np.maximum(diff, 0).mean(axis=1)
        bass[i:i+len(spect)] = np.maximum(diff[:, 1:10], 0).mean(axis=1)
        previous = spect[-1]
    flux -= np.median(flux)
    flux = np.maximum(0, flux)
    if flux.max() < .0001:
        return None, 0., [], []
    flux /= flux.max()
    local = np.flatnonzero((flux >= np.roll(flux, 1)) & (flux > np.roll(flux, -1)) & (flux > .08))
    peaks = []
    for j in local:
        if not peaks or j-peaks[-1] >= 8:
            peaks.append(int(j))
        elif flux[j] > flux[peaks[-1]]:
            peaks[-1] = int(j)
    points = [i*hop for i in peaks if i*hop < len(audio)]
    lo = math.floor(60*rate/(hop*p["max_bpm"]))
    hi = min(len(flux)//3, math.ceil(60*rate/(hop*p["min_bpm"])))
    if len(points) < 4 or hi <= lo:
        return None, 0., [], points
    flux = np.convolve(flux, [.1, .2, .4, .2, .1], "same")
    size = 1 << (2*len(flux)-1).bit_length()
    corr = np.fft.irfft(np.abs(np.fft.rfft(flux, n=size))**2, n=size)[:len(flux)//2]
    power = np.concatenate(([0.], np.cumsum(flux**2)))
    corr /= np.maximum(1e-8, np.sqrt(power[:0:-1][:len(corr)]*(power[-1]-power[:len(corr)])))
    # Require a local maximum: a subdivision just outside the BPM bounds
    # should not be mistaken for a strong beat at the range boundary.
    candidates = [k for k in range(lo, hi+1) if corr[k] > corr[k-1] and corr[k] >= corr[k+1]]
    if not candidates:
        return None, 0., [], points

    def evidence(k):
        score = corr[k]
        for multiple, weight in ((2, .42), (4, .32)):
            if multiple*k+2 < len(corr):
                score += weight*max(corr[multiple*k-2:multiple*k+3])
        return score*math.exp(-.26*math.log(60*rate/(k*hop*104))**2)

    lag = max(candidates, key=evidence)
    strength = float(corr[lag])
    if strength < .28:
        return None, round(strength, 4), [], points
    def refined(k):
        a, b, c = corr[k-1:k+2]
        return float(k + .5*(a-c)/(a+c-2*b))

    period = refined(lag)
    for multiple in (2, 4, 8):
        j = round(multiple*period)
        if j+4 >= len(corr):
            break
        k = max(range(j-3, j+4), key=lambda m: corr[m])
        if corr[k] > max(.28, corr[k-1], corr[k+1]):
            period = .25*period + .75*refined(k)/multiple
    period = min(max(period, 60*rate/(hop*p["max_bpm"])), 60*rate/(hop*p["min_bpm"]))
    positions = np.arange(len(flux))
    phases = np.arange(round(period))
    # Give bass and kick attacks extra weight to anchor the grid when hats
    # and treble subdivisions are stronger than the pulse.
    low = np.convolve(np.maximum(0, bass-np.median(bass)), [.1, .2, .4, .2, .1], "same")
    anchor = flux/flux.max() + 1.2*low/max(1.e-6, float(low.max()))
    phase = max(phases, key=lambda j: np.interp(np.arange(j, len(flux), period), positions, anchor).mean())
    if period - phase < 2:
        phase = 0
    grid = [round(float(t)*hop) for t in np.arange(phase, len(audio)/hop, period)]
    return round(60*rate/(period*hop), 3), round(strength, 4), grid, points


def _analyze(p, ctx):
    if p["min_bpm"] >= p["max_bpm"]:
        raise ValueError("min_bpm 须小于 max_bpm")
    audio, rate = _read_wav(ctx.file(p["src"]))
    candidates, chroma = _tonality(audio, rate)
    bpm, strength, beats, onsets = _rhythm(audio, rate, p)
    fps = Fraction(p["fps"])

    def positions(samples):
        return [{"sample": k, "time_s": round(k/rate, 6), "frame": round(k*fps/rate)} for k in samples]

    info = {"duration_s": len(audio)/rate, "sample_rate": rate, "fps": p["fps"], "bpm": bpm,
            "periodicity": strength, "beat_count": len(beats), "key_candidates": candidates}
    path = _save(ctx, "music-analysis.json", {**info, "chroma_c_to_b": chroma, "beats": positions(beats),
                                             "onsets": positions(onsets)})
    return {**info, "report": path}


def run(op: str, p: dict, ctx) -> dict:
    if op not in SPECS:
        raise ValueError("未知音乐操作")
    p = _params(op, p)
    if op == "music.sfx":
        return _sfx(p, ctx)
    if op == "music.analyze":
        return _analyze(p, ctx)
    if op in ("music.inspect", "music.render_midi"):
        info = _inspect(ctx.file(p["src"]))
        if op == "music.inspect":
            path = _save(ctx, "inspection.json", info)
            return {"report": path, **{k: v for k, v in info.items() if k not in ("notes", "markers")}}
        notes, n = _from_midi(info, p)
        return _render(ctx, "render", p, n, notes, {"tempos": info["tempos"], "meters": info["meters"],
                                                   "transpose": p["transpose"], "tail_s": p["tail_s"]})
    name = op.split(".")[1]
    bars, hits = [], []
    if op == "music.score":
        n = _length(p, 12*_SR, 1.2)
        notes, bpm, bars, hits = _compose(p, n)
    else:
        notes, n = _sequence(p)
        bpm = p["bpm"]
    notes = _ordered(notes, op == "music.sequence")
    chart = {"bpm": bpm, "ppq": _PPQ, "bars": bars, "hits": hits,
             "parameters": {k: v for k, v in p.items() if k != "events"}}
    result = _render(ctx, name, p, n, notes, chart)
    result.update({"midi": _write_midi(ctx, name, notes, bpm, n, bars, hits), "bpm": bpm})
    if bars:
        result["bar_count"] = len(bars)
    return result
