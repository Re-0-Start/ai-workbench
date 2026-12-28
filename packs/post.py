"""Local plain-text caption, chapter and single-track edit interchange tools."""
from collections import Counter
from fractions import Fraction
from math import ceil, floor
import html
import json
import re
from typing import NamedTuple
import unicodedata
import xml.etree.ElementTree as ET

__all__ = ["SPECS", "run"]

_END = 35_999_990  # ASS timecode limit, milliseconds
_MAX_CUES = 10_000
_MAX_TEXT = 2 * 1024**2
_SUB = ["py:pysubs2"]
_FF = [*_SUB, "tool:ffmpeg"]


def _number(lo, hi, default=None, desc="", kind="integer"):
    rule = {"type": kind, "minimum": lo, "maximum": hi}
    if default is not None:
        rule["default"] = default
    if desc:
        rule["description"] = desc
    return rule


def _choice(*values):
    return {"type": "string", "enum": list(values), "default": values[0]}


def _object(fields, *required):
    return {"type": "object", "properties": fields, "required": list(required), "additionalProperties": False}


def _array(item, high, low=1):
    return {"type": "array", "items": item, "minItems": low, "maxItems": high}


def _str(limit, desc=""):
    return {"type": "string", "minLength": 1, "maxLength": limit, "description": desc}


_VIDEO = {**_str(2048, "工作区本地 MP4、MOV、M4V、MKV、WebM 或 AVI"), "format": "file"}
_SUBFILE = {**_str(2048, "本地 .srt、.ass 或 .vtt，最大 2 MiB"), "format": "file"}
_ENCODING = _choice("utf-8-sig", "gb18030", "utf-16")
_READ = {"src": _SUBFILE, "encoding": _ENCODING}
_TEXT = _str(2048, "纯文本，允许单换行，禁止空行")
_CUE_FIELDS = {"start_ms": _number(0, _END), "end_ms": _number(1, _END), "text": _TEXT}
_CUE = _object({**_CUE_FIELDS, "index": _number(1, _MAX_CUES, desc="可接受读回序号，写出会按时间重新编号")},
               "start_ms", "end_ms", "text")
_EDIT = _object({**_CUE_FIELDS, "index": _number(1, _MAX_CUES, desc="原始序号，可修改起止时间或文本"),
                 "mode": _choice("replace", "append", "prepend")}, "index")
_POINT = _object({"source_ms": _number(0, _END), "target_ms": _number(0, _END)}, "source_ms", "target_ms")
_STYLE = _object({
    "font": _choice("Microsoft YaHei", "SimHei", "SimSun", "Arial", "Segoe UI", "Noto Sans CJK SC"),
    "color": {"type": "string", "pattern": "^#[0-9a-fA-F]{6}$", "default": "#FFFFFF"},
    "size": _number(18, 160, 58, "以 1080 行画布为基准"),
    "outline": _number(0, 12, 3, "描边宽度"),
    "margin": _number(0, 350, 66, "上下边距"),
    "position": _choice("bottom", "top", "center"),
})
_WRITE = {"format": _choice("srt", "vtt", "ass"), "style": _STYLE}
_OUT = ["subtitle", "count", "duration_ms"]
_LABEL = _str(96, "单行名称")
_CHAPTERS = _array(_object({"start_ms": _number(0, _END), "title": _LABEL}, "start_ms", "title"), 500)
_CLIP = _object({"src": _VIDEO, "start": _number(0, 14400, 0, "源入点，秒", "number"),
                 "end": _number(0.001, 14400, desc="源出点，秒，缺省至片尾，不含该帧", kind="number"),
                 "label": _LABEL, "subtitle": _SUBFILE}, "src")
_DEMO = [{"start_ms": 0, "title": "序幕"}, {"start_ms": 1200, "title": "出发"}]


def _spec(summary, tags, inputs, required, outputs, example, *, media=False):
    return {"summary": summary, "engine": "FFmpeg + pysubs2" if media else "pysubs2",
            "tags": ["后期", "postproduction", *tags], "inputs": inputs,
            "required": required, "outputs": outputs, "requires": _FF if media else _SUB,
            "example": example}


SPECS = {
    "post.subtitle_write": _spec(
        "由毫秒时间码和多行文本制作字幕 / author captions",
        ["字幕", "双语", "SRT", "ASS", "WebVTT"], {"cues": _array(_CUE, _MAX_CUES), **_WRITE},
        ["cues"], _OUT, {"cues": [{"start_ms": 0, "end_ms": 1800, "text": "出发吧。\nLet's go."}]}),
    "post.subtitle_read": _spec(
        "按原始序号分页读取字幕，提取对白 / read timed cues",
        ["字幕", "文本", "翻译", "台词", "transcript"],
        {**_READ, "first": _number(1, _MAX_CUES, 1, "从 1 开始的首条序号"), "limit": _number(1, 100, 30)},
        ["src"], ["count", "duration_ms", "cues", "more"], {"src": "dialogue.srt", "limit": 10}),
    "post.subtitle_convert": _spec(
        "转换字幕格式与编码，可按序号修订或追加译文 / convert or edit captions",
        ["字幕", "SRT", "ASS", "WebVTT", "GB18030", "双语", "翻译"],
        {**_READ, **_WRITE, "edits": _array(_EDIT, _MAX_CUES)}, ["src"], _OUT,
        {"src": "dialogue.srt", "format": "ass", "edits": [{"index": 1, "text": "Let's go.", "mode": "append"}]}),
    "post.subtitle_retime": _spec(
        "字幕平移、变速或两点同步校正漂移 / retime and synchronize subtitles",
        ["字幕", "偏移", "校时", "同步", "漂移", "drift"],
        {**_READ, **_WRITE, "offset_ms": _number(-_END, _END, 0, "正值延后"),
         "speed": _number(0.05, 20, 1, "视频播放倍速，先除以倍速再平移", "number"),
         "anchors": _array(_POINT, 2, 2), "clip": {"type": "boolean", "default": False,
                                                     "description": "裁掉出界部分，删除完全出界的字幕"},
         "limit_ms": _number(1, _END, _END, "成片时长上限")},
        ["src"], [*_OUT, "dropped", "clipped"], {"src": "dialogue.srt", "offset_ms": 180}),
    "post.subtitle_qc": _spec(
        "字幕质检，定位重叠、空档、阅读速度和断行 / subtitle timing and readability QC",
        ["字幕", "质检", "重叠", "校对", "CPS", "overlap"],
        {**_READ, "min_gap_ms": _number(0, 5000, 80), "min_duration_ms": _number(0, 60000, 700),
         "max_duration_ms": _number(1, _END, 7000), "max_chars": _number(1, 2048, 42, "每行字符数"),
         "max_lines": _number(1, 100, 2), "max_cps": _number(1, 200, 17, "每秒非空白字符数", "number"),
         "media_duration_ms": _number(1, _END)},
        ["src"], ["report", "count", "counts", "passed", "issues", "issue_count"],
        {"src": "dialogue.srt", "max_cps": 10, "max_chars": 20}),
    "post.subtitle_burn": _spec(
        "将字幕烧录到新 MP4，支持中文字体和描边 / burn in subtitles",
        ["字幕", "硬字幕", "压制", "内嵌", "libass", "burn-in"],
        {"src": _VIDEO, "subtitle": _SUBFILE, "style": _STYLE, "encoding": _ENCODING},
        ["src", "subtitle"], ["video", "subtitle", "count", "duration", "has_audio"],
        {"src": "cut.mp4", "subtitle": "dialogue.srt", "style": {"size": 62}}, media=True),
    "post.timeline": _spec(
        "生成 Shotcut、Final Cut Pro 和 EDL 剪辑时间线，随剪重排字幕 / export cut timeline",
        ["剪辑", "标记", "时间线", "Shotcut", "MLT", "FCPXML", "CMX", "EDL", "字幕套底"],
        {"clips": _array(_CLIP, 200), "title": {**_LABEL, "default": "Rough Cut"},
         "width": _number(16, 4096), "height": _number(16, 4096), "encoding": _ENCODING},
        ["clips"], ["mlt", "fcpxml", "edl", "manifest", "frames", "duration_ms", "fps", "chapters",
                    "subtitle", "cue_count", "join_clips"],
        {"clips": [{"src": "source.mp4", "start": 0, "end": 1.2, "label": "建立镜头"},
                   {"src": "source.mp4", "start": 2.0, "label": "特写"}]}, media=True),
    "post.chapters": _spec(
        "生成 FFmetadata、WebVTT 及可读章节表 / export chapter markers",
        ["章节", "书签", "标记", "metadata", "WebVTT"],
        {"duration_ms": _number(1, _END), "chapters": _CHAPTERS}, ["duration_ms", "chapters"],
        ["metadata", "vtt", "markers", "count"], {"duration_ms": 3800, "chapters": _DEMO}),
    "post.mux": _spec(
        "复制首路音视频并封装软字幕或章节到新 MP4 / mux soft captions and chapters",
        ["封装", "无重编码", "软字幕", "章节", "mov_text", "stream copy"],
        {"src": _VIDEO, "subtitle": _SUBFILE, "encoding": _ENCODING, "chapters": _CHAPTERS,
         "language": {"type": "string", "pattern": "^[a-z]{3}$", "default": "und",
                      "description": "字幕语言三字母代码，例如 zho、eng"}},
        ["src"], ["video", "has_audio", "duration", "chapter_count", "cue_count"],
        {"src": "cut.mp4", "subtitle": "dialogue.srt", "language": "zho", "chapters": _DEMO}, media=True),
}


def _checked(data, rule, name):
    """Also validate nested values for direct Python calls outside the launcher."""
    kind = rule["type"]
    valid = False
    if kind == "object" and type(data) is dict:
        fields = rule["properties"]
        if not (set(data) - fields.keys() or set(rule["required"]) - data.keys()):
            return {k: _checked(data.get(k, r.get("default")), r, k)
                    for k, r in fields.items() if k in data or "default" in r}
    elif kind == "array" and type(data) is list and rule["minItems"] <= len(data) <= rule["maxItems"]:
        return [_checked(x, rule["items"], name) for x in data]
    elif kind in ("integer", "number"):
        valid = ((type(data) is int or (kind == "number" and type(data) is float))
                 and rule["minimum"] <= data <= rule["maximum"])
    elif kind == "boolean":
        valid = type(data) is bool
    elif kind == "string" and type(data) is str:
        valid = (rule.get("minLength", 1) <= len(data) <= rule.get("maxLength", 2048)
                 and ("pattern" not in rule or re.fullmatch(rule["pattern"], data))
                 and ("enum" not in rule or data in rule["enum"]) and not _unsafe(data))
    if not valid:
        raise ValueError(f"参数 {name} 缺失、超出范围或含未知字段")
    return data


def _unsafe(text):
    return re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff\ufffe\uffff]", text)


def _label(text):
    if not text.strip() or len(text.splitlines()) != 1 or any(c in text for c in "\t\r\n"):
        raise ValueError("标题和标记须为非空单行文字")
    return text.strip()


def _save(ctx, name, text):
    path = ctx.out(name)
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(text)
    return str(path)


def _json(ctx, name, data):
    return _save(ctx, name, json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


class _Cue(NamedTuple):
    start: int
    end: int
    text: str


def _plain(text):
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if len(text) > 2048 or _unsafe(text) or re.search(r"\n[ \t]*\n", text):
        raise ValueError("单条字幕最多 2048 字符，请删除控制字符或空行")
    return text


def _unstyle(body):
    # Convert only known WebVTT/SRT markup. Decoding entities last preserves literal tags.
    body = re.sub(r"<br\s*/?>", "\n", body, flags=re.I)
    body = re.sub(r"</?(?:b|i|u|s|font|ruby|rt|v|lang|c)(?=[\s.>])[^<>]*>", "", body, flags=re.I)
    body = re.sub(r"<(?:\d{2}:)?\d{2}:\d{2}\.\d{3}>", "", body)
    body = re.sub(r"\{\\[^{}\n]*\}", "", body)
    return re.sub(r"&(?:[a-zA-Z]{2,16}|#[0-9]{1,7}|#x[0-9a-fA-F]{1,6});",
                  lambda m: html.unescape(m[0]), body)


def _blocks(data, fmt):
    from pysubs2.formats.subrip import SubripFormat
    from pysubs2.formats.webvtt import WebVTTFormat
    # pysubs2 shares one reader for both formats. Parse blocks separately to keep
    # WebVTT cue identifiers, settings and NOTE/STYLE sections out of dialogue.
    blocks = iter(re.split(r"\n[ \t]*\n", data.strip()))
    vtt = fmt == "vtt"
    if vtt:
        head = next(blocks, "")
        if not re.match(r"^WEBVTT(?:[ \t\n]|$)", head) or "-->" in head:
            raise ValueError("WebVTT 缺少 WEBVTT 文件头或其后空行")
        timestamp = r"(?:(\d{2,4}):)?([0-5]\d):([0-5]\d)\.(\d{3})"
        parse = WebVTTFormat.timestamp_to_ms
    else:
        timestamp = r"(\d{1,2}):([0-5]\d):([0-5]\d)[,.](\d{1,3})"
        parse = SubripFormat.timestamp_to_ms
    pattern = re.compile(timestamp + r"[ \t]+-->[ \t]+" + timestamp + r"(?:[ \t]+[^\n]*)?")
    for n, block in enumerate(blocks, 1):
        block = block.strip()
        if not block or (vtt and re.match(r"^(?:NOTE|STYLE|REGION)(?:[ \t\n]|$)", block)):
            continue
        lines = block.split("\n")
        if "-->" not in lines[0] and (vtt or lines[0].strip().isdecimal()):
            lines.pop(0)
        match = lines and pattern.fullmatch(lines[0].strip())
        if not match or "-->" in "\n".join(lines[1:]):
            raise ValueError(f"字幕块 {n} 时间码无法解析，请检查格式和分隔空行")
        stamps = match.groups()
        yield _Cue(parse(stamps[:4]), parse(stamps[4:]), _plain(_unstyle("\n".join(lines[1:]))))


def _ass_dialogue(data):
    import pysubs2
    # Never forward embedded fonts, drawings, script info, project paths or
    # custom styles to a renderer. Only timed textual Dialogue rows are read.
    events = []
    active = False
    for row in data.split("\n"):
        row = row.strip()
        if row.startswith("["):
            active = row.lower() == "[events]"
        elif active and row.lower().startswith("format:"):
            fields = [x.strip().lower() for x in row[7:].split(",")]
            if fields != "layer start end style name marginl marginr marginv effect text".split():
                raise ValueError("仅支持 ASS 标准 Events 字段顺序")
        elif active and row.lower().startswith("dialogue:"):
            fields = row[9:].strip().split(",", 9)
            if len(fields) != 10 or any(not re.fullmatch(r"-?\d{1,2}:[0-5]\d:[0-5]\d\.\d{1,3}", s.strip())
                                        for s in fields[1:3]):
                raise ValueError("ASS 对白时间码或字段不完整")
            if not re.search(r"\{[^{}]*\\p[1-9]", fields[9]):
                events.append(f"Dialogue: 0,{fields[1]},{fields[2]},Default,,0,0,0,,{fields[9]}")
            if len(events) > _MAX_CUES:
                raise ValueError("字幕条数超限")
    parsed = pysubs2.SSAFile.from_string("[Events]\n" + "\n".join(events), format_="ass")
    for line in parsed:
        yield _Cue(line.start, line.end, _plain(line.plaintext))


def _load(ctx, name, encoding):
    if name.startswith(("\\\\", "//")) or ":" in re.sub(r"^[A-Za-z]:[\\/]", "", name):
        raise ValueError("仅支持工作区内本地字幕")
    path = ctx.file(name)
    fmt = path.suffix[1:].lower()
    if fmt not in ("srt", "vtt", "ass") or str(path).startswith(("\\\\", "//")):
        raise ValueError("需要本地 SRT、ASS 或 WebVTT 文件")
    with path.open("rb") as src:
        raw = src.read(_MAX_TEXT + 1)
    if len(raw) > _MAX_TEXT:
        raise ValueError("字幕文件须小于或等于 2 MiB")
    try:
        data = raw.decode(encoding).replace("\r\n", "\n").replace("\r", "\n")
    except UnicodeError:
        raise ValueError("字幕编码不匹配，请检查 encoding 参数") from None
    if _unsafe(data) or data.count("\n") > 100_000 or any(len(s) > 4096 for s in data.split("\n")):
        raise ValueError("字幕文件超出行数、行长或字符限制")
    cues = []
    for cue in (_ass_dialogue(data) if fmt == "ass" else _blocks(data, fmt)):
        if len(cues) >= _MAX_CUES or max(abs(cue.start), abs(cue.end)) > _END:
            raise ValueError("字幕超出 10000 条或时长范围")
        cues.append(cue)
    if not cues:
        raise ValueError("未找到有效的文本字幕")
    return cues


def _valid(cues):
    if not 1 <= len(cues) <= _MAX_CUES:
        raise ValueError("至少需要一条有效字幕，最多 10000 条")
    for i, (start, end, text) in enumerate(cues, 1):
        if not 0 <= start < end <= _END or not text.strip():
            raise ValueError(f"第 {i} 条字幕为空、越界或时间码无效")
    if sum(len(x.text) for x in cues) > _MAX_TEXT:
        raise ValueError("字幕总长度超限")


def _stamp(ms, fmt="vtt"):
    from pysubs2.formats.subrip import SubripFormat
    from pysubs2.formats.webvtt import WebVTTFormat
    return (WebVTTFormat if fmt == "vtt" else SubripFormat).ms_to_timestamp(ms)


def _ass_text(cues, style, aspect):
    import pysubs2
    style = _checked(style, _STYLE, "style")
    width = max(128, round(1080 * aspect))
    subs = pysubs2.SSAFile()
    subs.info.update(PlayResX=str(width), PlayResY="1080", ScaledBorderAndShadow="yes", WrapStyle="0")
    rgb = bytes.fromhex(style["color"][1:])
    pos = {"top": 8, "bottom": 2, "center": 5}[style["position"]]
    subs.styles["Default"] = pysubs2.SSAStyle(
        fontname=style["font"], fontsize=style["size"], primarycolor=pysubs2.Color(*rgb),
        outlinecolor=pysubs2.Color(0, 0, 0), alignment=pysubs2.Alignment(pos), outline=style["outline"],
        shadow=0, marginl=round(width * 0.05), marginr=round(width * 0.05), marginv=style["margin"])
    for start, end, text in cues:
        if re.search(r"[{}]|\\[Nnh]", text):
            raise ValueError("ASS 纯文本不能含花括号或反斜杠换行指令，请改用实际换行或 SRT")
        line = pysubs2.SSAEvent(start=start, end=end)
        line.plaintext = text
        subs.append(line)
    return subs.to_string("ass", header_notice="AI Workbench")


def _serialize(cues, fmt, style=None, aspect=16/9):
    _valid(cues)
    ordered = sorted(cues, key=lambda cue: cue.start)
    if fmt == "ass":
        rounded = [_Cue((c.start + 5) // 10 * 10, (c.end + 5) // 10 * 10, c.text) for c in ordered]
        _valid(rounded)
        data = _ass_text(rounded, style or {}, aspect)
        ordered = rounded
    else:
        if style is not None:
            raise ValueError("style 参数仅用于 ASS 或字幕烧录")
        def escape(text):
            if fmt == "vtt":
                return html.escape(text, quote=False)
            # SRT readers vary in their treatment of HTML entities. Preserve
            # ordinary punctuation and escape only ambiguous subtitle syntax.
            text = re.sub(r"&(?=(?:[a-zA-Z]{2,16}|#[0-9]{1,7}|#x[0-9a-fA-F]{1,6});)", "&amp;", text)
            text = re.sub(r"<(?=/?[a-zA-Z]|(?:\d{2}:)?\d{2}:\d{2}\.)", "&lt;", text)
            text = re.sub(r"\{(?=\\)", "&#123;", text)
            return text.replace("-->", "--&gt;")
        data = ("WEBVTT\n\n" if fmt == "vtt" else "") + "".join(
            f"{i}\n{_stamp(a, fmt)} --> {_stamp(b, fmt)}\n{escape(text)}\n\n"
            for i, (a, b, text) in enumerate(ordered, 1))
    if len(data.encode("utf-8")) > _MAX_TEXT:
        raise ValueError("生成字幕大于 2 MiB，请拆分输入")
    return data, ordered


def _emit(ctx, cues, p, aspect=16/9):
    fmt = p["format"]
    data, ordered = _serialize(cues, fmt, p.get("style"), aspect)
    path = _save(ctx, "captions." + fmt, data)
    return {"subtitle": path, "count": len(ordered), "duration_ms": max(c.end for c in ordered)}


def _retime(ctx, p, cues):
    _valid(cues)
    if "anchors" in p:
        a, b = p["anchors"]
        dx = b["source_ms"] - a["source_ms"]
        dy = b["target_ms"] - a["target_ms"]
        if dx <= 0 or dy <= 0 or p["speed"] != 1 or p["offset_ms"] != 0:
            raise ValueError("两个同步点的源和目标时间须递增，并与倍速、偏移互斥")
        scale = Fraction(dy, dx)
        shift = a["target_ms"] - scale * a["source_ms"]
    else:
        scale = 1 / Fraction(str(p["speed"]))
        shift = p["offset_ms"]
    mapped = []
    clipped = 0
    limit = p["limit_ms"]
    for cue in cues:
        start, end = (round(t * scale + shift) for t in (cue.start, cue.end))
        if start < 0 or end > limit:
            if not p["clip"]:
                raise ValueError("调整后的字幕超出成片范围，允许裁切时请设置 clip=true")
            if end <= 0 or start >= limit:
                continue
            start, end = max(0, start), min(limit, end)
            clipped += 1
        mapped.append(_Cue(start, end, cue.text))
    return {**_emit(ctx, mapped, p), "clipped": clipped, "dropped": len(cues) - len(mapped)}


def _qc(ctx, cues, p):
    if p["min_duration_ms"] > p["max_duration_ms"]:
        raise ValueError("最短时长不能大于最长时长")
    issues = []

    def add(index, code, **detail):
        issues.append({"index": index, "code": code, **detail})

    valid = []
    for i, (start, end, text) in enumerate(cues, 1):
        if i > 1 and start < cues[i-2].start:
            add(i, "out_of_order", previous=i-1)
        if not text.strip():
            add(i, "empty")
        if end > p.get("media_duration_ms", _END):
            add(i, "past_end", end_ms=end)
        if start < 0 or start >= end:
            add(i, "invalid_time", start_ms=start, end_ms=end)
            continue
        valid.append((start, i, end))
        duration = end - start
        if duration < p["min_duration_ms"]:
            add(i, "short", duration_ms=duration)
        if duration > p["max_duration_ms"]:
            add(i, "long", duration_ms=duration)
        lines = unicodedata.normalize("NFC", text).split("\n")
        longest = max(map(len, lines))
        if longest > p["max_chars"]:
            add(i, "line_length", chars=longest)
        if len(lines) > p["max_lines"]:
            add(i, "line_count", lines=len(lines))
        cps = sum(not c.isspace() for line in lines for c in line) * 1000 / duration
        if cps > p["max_cps"]:
            add(i, "speed", cps=round(cps, 2))
    # Track the furthest ending cue, even if shorter nested cues appear in between.
    far, previous = -1, None
    for start, i, end in sorted(valid):
        gap = start - far
        if previous and gap < p["min_gap_ms"]:
            add(i, "overlap" if gap < 0 else "gap", previous=previous, gap_ms=gap)
        if end > far:
            far, previous = end, i
    issues.sort(key=lambda issue: issue["index"])
    stats = {"count": len(cues), "passed": not issues, "issue_count": len(issues),
             "counts": dict(Counter(issue["code"] for issue in issues))}
    thresholds = {k: v for k, v in p.items() if k not in _READ}
    report = _json(ctx, "quality.json", {**stats, "thresholds": thresholds, "issues": issues})
    return {**stats, "report": report, "issues": issues[:100]}


def _chapters(ctx, chapters, duration):
    if chapters[0]["start_ms"] != 0:
        raise ValueError("首章必须从 0 毫秒开始")
    metadata = [";FFMETADATA1"]
    markers, cues = [], []
    for i, chapter in enumerate(chapters):
        title = _label(chapter["title"])
        start = chapter["start_ms"]
        end = chapters[i+1]["start_ms"] if i+1 < len(chapters) else duration
        if start >= end:
            raise ValueError("章节起点必须严格递增且早于片尾")
        escaped = re.sub(r"([\\=;#])", r"\\\1", title)
        metadata.extend(["[CHAPTER]", "TIMEBASE=1/1000", f"START={start}", f"END={end}", "title=" + escaped])
        markers.append(f"{_stamp(start)}  {title}")
        cues.append(_Cue(start, end, title))
    return {"metadata": _save(ctx, "chapters.ffmeta", "\n".join(metadata) + "\n"),
            "vtt": _save(ctx, "chapters.vtt", _serialize(cues, "vtt")[0]),
            "markers": _save(ctx, "markers.txt", "\n".join(markers) + "\n"), "count": len(chapters)}


def _media(ctx, p, burn):
    # Share video.py's format/signature checks, protocol restrictions, bounded
    # subprocess, probing and encode settings. Never use an input path as a filter.
    from packs import video
    if "subtitle" not in p and "chapters" not in p:
        raise ValueError("至少提供字幕文件或章节列表")
    src = video._local(ctx, p["src"])
    info = video._probe(ctx, src)
    duration = round(info["duration"] * 1000)
    cues = _load(ctx, p["subtitle"], p["encoding"]) if "subtitle" in p else []
    if cues:
        _valid(cues)
        if max(c.end for c in cues) > duration + 5:
            raise ValueError("字幕越过片尾，请先用 post.subtitle_retime 裁切")
    if burn:
        filters = video._call(ctx, ["-filters"], mode="filters", timeout=15)
        if not re.search(r"\bass\s+V->V\b", filters):
            raise RuntimeError("烧录需要带 libass 的 FFmpeg，请使用工作台随附版本")
        aspect = info["display_width"] / info["display_height"]
        captions = _emit(ctx, cues, {**p, "format": "ass"}, aspect)
        movie = video._simple(ctx, src, info, {}, ["ass=filename=captions.ass"], cwd=ctx.output)
        return {**movie, **captions}

    inputs, maps = video._input(src), ["-map", "0:V:0", "-map", "0:a:0?"]
    # Disable only global and stream tag copying. The unqualified -map_metadata
    # -1 also suppresses the titles on explicitly imported chapters in FFmpeg 9.
    options = ["-map_metadata:g", "-1", "-map_metadata:s", "-1", "-c", "copy"]
    if cues:
        ordered = sorted(cues, key=lambda c: c.start)
        if any(a.end > b.start for a, b in zip(ordered, ordered[1:])):
            raise ValueError("MP4 软字幕不能重叠，请先检查时间码或选择烧录")
        # FFmpeg's WebVTT decoder resolves &amp; and &lt; before writing mov_text.
        sub = _emit(ctx, ordered, {"format": "vtt"})
        inputs.extend(["-protocol_whitelist", "file", "-f", "webvtt", "-i", sub["subtitle"]])
        maps.extend(["-map", "1:s:0"])
        options.extend(["-c:s", "mov_text", "-metadata:s:s:0", "language=" + p["language"]])
    chapters = p.get("chapters", [])
    if chapters:
        chapter_files = _chapters(ctx, chapters, duration)
        inputs.extend(["-protocol_whitelist", "file", "-f", "ffmetadata", "-i", chapter_files["metadata"]])
        options.extend(["-map_chapters", "2" if cues else "1"])
    else:
        options.extend(["-map_chapters", "-1"])
    path = ctx.out("delivery.mp4")
    if path.exists():
        raise FileExistsError("输出已存在")
    try:
        video._call(ctx, ["-xerror", *inputs, *maps, *options, "-movflags", "+faststart",
                          "-fs", str(video._MAX_OUTPUT), str(path)])
        if path.stat().st_size >= video._MAX_OUTPUT - 4096:
            raise RuntimeError("输出超过 8 GiB 限制")
        output = video._probe(ctx, path)
        if abs(output["duration"] - info["duration"]) > 0.1 or output["has_audio"] != info["has_audio"]:
            raise RuntimeError("封装后音轨或时长不符，请检查输入编码与 MP4 的兼容性")
        return {**output, "video": str(path), "chapter_count": len(chapters), "cue_count": len(cues)}
    except Exception:
        path.unlink(missing_ok=True)
        raise


def _rate(fps):
    for candidate in (24, 25, 30, 50, 60, Fraction(24000, 1001), Fraction(30000, 1001), Fraction(60000, 1001)):
        if abs(fps - float(candidate)) < 0.006:
            return Fraction(candidate)
    raise ValueError("时间线需要常用恒定帧率，请先通过 video.export 转换")


def _time(frames, rate):
    return f"{frames / rate}s"


def _tc(frames, rate):
    seconds, ff = divmod(frames, round(rate))
    minutes, ss = divmod(seconds, 60)
    hh, mm = divmod(minutes, 60)
    return f"{hh:02}:{mm:02}:{ss:02}:{ff:02}"


def _xml(ctx, name, root):
    ET.indent(root, space="  ")
    return _save(ctx, name, '<?xml version="1.0" encoding="UTF-8"?>\n' +
                 ET.tostring(root, encoding="unicode") + "\n")


def _prop(parent, name, data):
    ET.SubElement(parent, "property", name=name).text = str(data)


def _mlt(ctx, title, assets, edits, width, height, rate, length):
    root = ET.Element("mlt", LC_NUMERIC="C", title=title)
    ratio = Fraction(width, height)
    ET.SubElement(root, "profile", description=title, width=str(width), height=str(height),
                  progressive="1", sample_aspect_num="1", sample_aspect_den="1",
                  display_aspect_num=str(ratio.numerator), display_aspect_den=str(ratio.denominator),
                  frame_rate_num=str(rate.numerator), frame_rate_den=str(rate.denominator), colorspace="709")
    for src, asset in assets.items():
        producer = ET.SubElement(root, "producer", id=asset["ref"], out=str(asset["frames"] - 1))
        _prop(producer, "resource", src.as_posix())
        _prop(producer, "mlt_service", "avformat")
        _prop(producer, "length", asset["frames"])
    playlist = ET.SubElement(root, "playlist", id="main_bin")
    for asset in assets.values():
        ET.SubElement(playlist, "entry", producer=asset["ref"], out=str(asset["frames"] - 1))
    black = ET.SubElement(root, "producer", id="black", out=str(length - 1))
    _prop(black, "resource", "black")
    _prop(black, "mlt_service", "color")
    _prop(black, "length", length)
    bg = ET.SubElement(root, "playlist", id="background")
    ET.SubElement(bg, "entry", producer="black", out=str(length - 1))
    track = ET.SubElement(root, "playlist", id="playlist0")
    _prop(track, "shotcut:video", 1)
    _prop(track, "shotcut:name", "V1")
    for edit in edits:
        # MLT uses an inclusive out, unlike FCPXML, CMX and our manifest.
        ET.SubElement(track, "entry", {"producer": edit["ref"], "in": str(edit["in"]),
                                       "out": str(edit["out"] - 1)})
    tractor = ET.SubElement(root, "tractor", id="tractor0", title=title, out=str(length - 1))
    _prop(tractor, "shotcut", 1)
    _prop(tractor, "shotcut:projectAudioChannels", 2)
    markers = ET.SubElement(tractor, "properties", name="shotcut:markers")
    for i, edit in enumerate(edits):
        point = ET.SubElement(markers, "properties", name=str(i))
        _prop(point, "text", edit["label"])
        _prop(point, "start", _stamp(edit["start_ms"]))
        _prop(point, "end", _stamp(edit["start_ms"]))
        _prop(point, "color", "#00A5C6")
    ET.SubElement(tractor, "track", producer="background")
    ET.SubElement(tractor, "track", producer="playlist0")
    mix = ET.SubElement(tractor, "transition", id="mix")
    for key, value in (("a_track", 0), ("b_track", 1), ("mlt_service", "mix"),
                       ("always_active", 1), ("sum", 1)):
        _prop(mix, key, value)
    return _xml(ctx, "timeline.mlt", root)


def _fcp(ctx, title, assets, edits, width, height, rate, length):
    root = ET.Element("fcpxml", version="1.10")
    resources = ET.SubElement(root, "resources")
    formats = {}

    def video_format(w, h):
        if (w, h) not in formats:
            ref = "fmt" + str(len(formats) + 1)
            ET.SubElement(resources, "format", id=ref, width=str(w), height=str(h), frameDuration=_time(1, rate))
            formats[w, h] = ref
        return formats[w, h]

    project_format = video_format(width, height)
    for src, asset in assets.items():
        ref = video_format(asset["width"], asset["height"])
        item = ET.SubElement(resources, "asset", id=asset["ref"], name=src.name, start="0s",
                             duration=_time(asset["frames"], rate), hasVideo="1", format=ref)
        if asset["has_audio"]:
            item.set("hasAudio", "1")
        ET.SubElement(item, "media-rep", kind="original-media", src=src.as_uri())
    project = ET.SubElement(root, "project", name=title)
    seq = ET.SubElement(project, "sequence", format=project_format, tcStart="0s", tcFormat="NDF",
                        duration=_time(length, rate))
    spine = ET.SubElement(seq, "spine")
    for cut in edits:
        start = _time(cut["in"], rate)
        clip = ET.SubElement(spine, "asset-clip", ref=cut["ref"], name=cut["label"], start=start,
                             offset=_time(cut["record_in"], rate), duration=_time(cut["out"] - cut["in"], rate))
        ET.SubElement(clip, "marker", start=start, duration=_time(1, rate), value=cut["label"])
    return _xml(ctx, "timeline.fcpxml", root)


def _edl(ctx, title, edits, rate):
    lines = ["TITLE: " + title, "FCM: NON-DROP FRAME", ""]
    for n, cut in enumerate(edits, 1):
        times = " ".join(_tc(cut[k], rate) for k in ("in", "out", "record_in", "record_out"))
        lines.extend([f"{n:03}  {cut['reel']} V     C        {times}", "* FROM CLIP NAME: " + cut["file"], ""])
    return _save(ctx, "timeline.edl", "\n".join(lines) + "\n")


def _timeline(ctx, p):
    from packs import video
    title = _label(p["title"])
    assets, source_cues = {}, {}
    edits, captions, chapters, join_clips = [], [], [], []
    cursor = 0
    rate = None
    for n, item in enumerate(p["clips"], 1):
        src = video._local(ctx, item["src"])
        if src not in assets:
            if len(assets) >= 32 or _unsafe(str(src)) or any(c in str(src) for c in "\r\n\t"):
                raise ValueError("时间线最多 32 个不同源文件，路径不能含控制符")
            info = video._probe(ctx, src)
            fps = _rate(info["fps"])
            if rate and rate != fps:
                raise ValueError("素材帧率不一致，先使用 video.export 统一帧率")
            rate = fps
            frames = round(Fraction(str(info["duration"])) * rate)
            assets[src] = {"ref": f"asset{len(assets) + 1}", "reel": f"R{len(assets) + 1:07d}",
                           "frames": frames, "width": info["display_width"], "height": info["display_height"],
                           "has_audio": info["has_audio"], "duration": info["duration"]}
        asset = assets[src]
        first = round(Fraction(str(item["start"])) * rate)
        end = item.get("end", asset["duration"])
        last = round(Fraction(str(end)) * rate)
        if end > asset["duration"] + 0.005 or not 0 <= first < last <= asset["frames"]:
            raise ValueError(f"第 {n} 个片段超出素材时长或量化后不足一帧")
        stop = cursor + last - first
        if stop / rate > 14400:
            raise ValueError("时间线最长 4 小时")
        label = _label(item.get("label", f"{n:03} {src.stem[:88]}"))
        at = round(cursor * 1000 / rate)
        chapters.append({"start_ms": at, "title": label})
        join_clips.append({"src": str(src), "start": float(first / rate),
                           "end": min(float(last / rate), asset["duration"])})
        edits.append({"file": src.name, "ref": asset["ref"], "reel": asset["reel"], "label": label,
                      "in": first, "out": last, "record_in": cursor, "record_out": stop, "start_ms": at})
        if "subtitle" in item:
            key = item["subtitle"]
            if key not in source_cues:
                if len(source_cues) >= 32:
                    raise ValueError("最多引用 32 个不同字幕文件")
                source_cues[key] = _load(ctx, key, p["encoding"])
                _valid(source_cues[key])
            lo, hi = first * 1000 / rate, last * 1000 / rate
            shift = (cursor - first) * 1000 / rate
            # Cue timestamps are integer milliseconds. Compare integers for rejection
            # and retain exact frame fractions for clipping and the final rounding.
            lower, upper = floor(lo), ceil(hi)
            for cue in source_cues[key]:
                if cue.end <= lower or cue.start >= upper:
                    continue
                a, b = round(max(cue.start, lo) + shift), round(min(cue.end, hi) + shift)
                if a < b:
                    captions.append(_Cue(a, b, cue.text))
                if len(captions) > _MAX_CUES:
                    raise ValueError("重排后字幕超过 10000 条")
        cursor = stop
    first_asset = next(iter(assets.values()))
    width, height = p.get("width", first_asset["width"]), p.get("height", first_asset["height"])
    if (("width" in p) != ("height" in p) or min(width, height) < 16 or max(width, height) > 4096
            or width % 2 or height % 2):
        raise ValueError("请成对指定 16–4096 范围内的偶数项目宽高")
    stats = {"frames": cursor, "duration_ms": round(cursor * 1000 / rate),
             "fps": str(rate), "chapters": chapters, "cue_count": len(captions)}
    manifest = {**stats, "title": title, "width": width, "height": height,
                "timecode": "NDF", "out_exclusive": True, "edits": edits}
    args = (ctx, title, assets, edits, width, height, rate, cursor)
    result = {**stats, "join_clips": join_clips, "subtitle": "",
              "mlt": _mlt(*args), "fcpxml": _fcp(*args), "edl": _edl(ctx, title, edits, rate),
              "manifest": _json(ctx, "timeline.json", manifest)}
    if captions:
        result["subtitle"] = _emit(ctx, captions, {"format": "srt"})["subtitle"]
    return result


def run(op: str, p: dict, ctx) -> dict:
    spec = SPECS[op]
    p = _checked(p, _object(spec["inputs"], *spec["required"]), op)
    if op == "post.chapters":
        return _chapters(ctx, p["chapters"], p["duration_ms"])
    if op == "post.timeline":
        return _timeline(ctx, p)
    if op in ("post.subtitle_burn", "post.mux"):
        return _media(ctx, p, op == "post.subtitle_burn")
    if op == "post.subtitle_write":
        return _emit(ctx, [_Cue(c["start_ms"], c["end_ms"], _plain(c["text"])) for c in p["cues"]], p)
    cues = _load(ctx, p["src"], p["encoding"])
    if op == "post.subtitle_read":
        first = p["first"] - 1
        page = [{"index": index, "start_ms": c.start, "end_ms": c.end, "text": c.text}
                for index, c in enumerate(cues[first:first+p["limit"]], first + 1)]
        return {"cues": page, "count": len(cues), "duration_ms": max(c.end for c in cues),
                "more": first + len(page) < len(cues)}
    if op == "post.subtitle_qc":
        return _qc(ctx, cues, p)
    if op == "post.subtitle_retime":
        return _retime(ctx, p, cues)
    seen = set()
    for edit in p.get("edits", []):
        i = edit["index"] - 1
        if i >= len(cues) or i in seen:
            raise ValueError("修订序号重复或超出字幕条数")
        seen.add(i)
        if not edit.keys() & _CUE_FIELDS.keys() or ("text" not in edit and edit["mode"] != "replace"):
            raise ValueError("修订需指定起止时间或文本，追加模式需要新文本")
        text = _plain(edit.get("text", cues[i].text))
        if not text:
            raise ValueError("修订文本不能为空")
        if edit["mode"] == "append":
            text = cues[i].text + "\n" + text
        elif edit["mode"] == "prepend":
            text += "\n" + cues[i].text
        cues[i] = _Cue(edit.get("start_ms", cues[i].start), edit.get("end_ms", cues[i].end), _plain(text))
    return _emit(ctx, cues, p)
