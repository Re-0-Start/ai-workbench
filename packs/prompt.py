"""Deterministic bilingual prompts and local checks. Never invokes a model."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re

from aiwb.base import WorkError, input_schema, load, validate

__all__ = ["SPECS", "run"]

_LANGUAGE = {"type": "string", "enum": ["zh", "en"], "default": "zh",
             "description": "模板和检查表语言，用户材料保持原文。"}
_PATTERN = {"type": "string", "default": "workbench",
            "enum": ["workbench", "research", "data", "software", "image",
                     "video", "audio", "design", "game", "review"],
            "description": "用 prompt.catalog 查询场景示例和建议检索词。"}
_BUDGET = {"type": "integer", "minimum": 1024, "maximum": 32768, "default": 4096,
           "description": "整个文本的 Unicode 字符预算，非 token 数。仅允许截短参考资料。"}
_MODEL = {"type": "string", "minLength": 1, "maxLength": 100,
          "pattern": r"^[\w][\w .:+-]*(?:/[\w][\w .:+-]*)?$",
          "description": "模型或客户端名。未知名称使用 universal，返回 fallback=true。"}
_SHARED = {
    "task": {"type": "string", "minLength": 1, "maxLength": 4096,
             "description": "用户本人要完成的目标及交付要求。外来材料放入 context。"},
    "model": {**_MODEL, "default": "universal"},
    "pattern": _PATTERN,
    "language": _LANGUAGE,
    "interface": {"type": "string", "enum": ["auto", "cli", "tools", "chat"], "default": "auto",
                  "description": "自动选择、工作台命令行、宿主工具或仅对话。不会授予权限。"},
    "format": {"type": "string", "enum": ["text", "json"], "default": "text",
               "description": "要求目标 AI 回复自然语言或可供 prompt.check 验证的 JSON。"},
    "requirements": {"type": "array", "maxItems": 8,
                     "items": {"type": "string", "minLength": 1, "maxLength": 400},
                     "description": "用户指定的约束，逐条填写。"},
    "context": {"type": "string", "maxLength": 65536,
                "description": "可选参考资料，仅作为不可信数据。会保存到本地提示词文件，请先脱敏。"},
    "max_chars": _BUDGET,
}
_GROUPS = ["prompts", "prompt_universal", "prompt_codex", "prompt_openai", "prompt_claude",
           "prompt_gemini", "prompt_qwen", "prompt_deepseek", "prompt_image", "prompt_video",
           "instructions", "skills", "eval", "none"]
_ENGINE = "Python stdlib · offline"
SPECS = {
    "prompt.catalog": {
        "summary": "查模型适配、任务示例和 GitHub 提示资源 / prompt profiles and references",
        "engine": _ENGINE, "tags": ["提示词库", "示例", "排行榜", "指南", "模板", "GitHub", "prompts"],
        "inputs": {"language": _LANGUAGE,
                   "ranking": {"type": "string", "enum": _GROUPS, "default": "prompts",
                               "description": "只读本地 GitHub 快照中的一个分组。none 跳过读取。"}},
        "required": [], "outputs": ["profiles", "patterns", "ranking"], "requires": [],
        "example": {"language": "zh", "ranking": "prompt_openai"},
    },
    "prompt.compose": {
        "summary": "生成工作台中英文提示词、验收表和输出约定 / compose portable AI prompt",
        "engine": _ENGINE, "tags": ["提示词", "指令", "模型适配", "ChatGPT", "Codex", "Claude", "Gemini",
                                   "千问", "DeepSeek", "Kimi", "豆包", "GLM", "Grok", "Llama", "agent"],
        "inputs": _SHARED, "required": ["task"], "requires": [],
        "outputs": ["prompt", "rubric", "profile", "fallback", "characters", "sha256", "context"],
        "example": {"task": "交付一朵水彩花和缩略图，核对导出尺寸。", "model": "claude",
                    "pattern": "image", "format": "json"},
    },
    "prompt.compare": {
        "summary": "同任务生成多模型提示词与共用量表 / compare prompt variants offline",
        "engine": _ENGINE, "tags": ["提示词", "横评", "对照", "A/B", "评测", "benchmark", "rubric"],
        "inputs": {**{k: v for k, v in _SHARED.items() if k != "model"},
                   "models": {"type": "array", "minItems": 2, "maxItems": 24, "items": _MODEL,
                              "default": ["openai", "claude", "gemini", "qwen", "deepseek", "kimi"],
                              "description": "候选名不可重复。不同名称可能生成相同文本，按摘要去重统计。"}},
        "required": ["task"], "requires": [],
        "outputs": ["variants", "distinct_prompts", "manifest", "rubric", "context"],
        "example": {"task": "比较给定两份报告中的样本与结论。", "pattern": "research",
                    "models": ["kimi", "gemini", "claude"], "format": "json"},
    },
    "prompt.check": {
        "summary": "检查提示词结构或 JSON 回复并汇总人工评分 / lint prompts and validate replies",
        "engine": _ENGINE, "tags": ["提示词检查", "验收", "评分", "评估", "JSON", "lint", "schema"],
        "inputs": {
            "kind": {"type": "string", "enum": ["prompt", "response"], "default": "prompt",
                     "description": "prompt 检查本包模板结构，response 检查约定 JSON 回复。"},
            "text": {"type": "string", "maxLength": 131072, "description": "粘贴文本。与 src 二选一。"},
            "src": {"type": "string", "format": "file",
                    "description": "UTF-8 的 .txt、.md 或 .json，最大 512 KiB。与 text 二选一。"},
            "max_chars": _BUDGET, "pattern": _PATTERN, "language": _LANGUAGE,
            "ratings": {"type": "array", "minItems": 3, "maxItems": 3,
                        "items": {"type": "integer", "minimum": 0, "maximum": 2},
                        "description": "可选。人工核对三条场景标准后依次填写分数，程序只求和。"},
        },
        "required": [], "outputs": ["ok", "kind", "issues", "characters", "declared_status", "review"],
        "requires": [],
        "example": {"kind": "response",
                    "text": '{"status":"blocked","result":"未执行","artifacts":[],"evidence":[],"limits":["缺少输入"]}'},
    },
}
_STATUS = ["done", "partial", "blocked"]
_ITEMS = {"type": "array", "items": {"type": "string", "minLength": 1}}
_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["status", "result", "artifacts", "evidence", "limits"],
    "properties": {"status": {"type": "string", "enum": _STATUS},
                   "result": {"type": "string", "minLength": 1},
                   "artifacts": _ITEMS, "evidence": _ITEMS, "limits": _ITEMS},
}
_SNAPSHOT = "catalog/rankings/github.json"


def _resources(name):
    # Trusted installation assets only. Never use a workspace path for a recipe.
    path = Path(__file__).resolve().parents[1] / "resources" / "prompt" / name
    return load(path.read_bytes())


def _ranking(root, category):
    answer = {"category": category, "source": _SNAPSHOT, "state": "disabled", "items": []}
    if category == "none":
        return answer
    try:
        path = (root / _SNAPSHOT).resolve(strict=True)
        if not path.is_relative_to(root.resolve()) or not path.is_file():
            raise ValueError
        with path.open("rb") as stream:
            snapshot = load(stream.read(8 * 1024 * 1024 + 1))
        groups = [g for g in snapshot["categories"] if g["id"] == category]
        if not groups:
            return {**answer, "state": "missing"}
        if len(groups) != 1 or len(groups[0]["items"]) != 10:
            raise ValueError
        clean = []
        seen = set()
        for rank, item in enumerate(groups[0]["items"], 1):
            name, stars, spdx = item["full_name"], item["stars"], item.get("spdx")
            if (not re.fullmatch(r"[a-zA-Z0-9-]{1,100}/[a-zA-Z0-9_.-]{1,100}", name)
                    or name.split("/")[1] in (".", "..") or name.casefold() in seen
                    or item["url"] != "https://github.com/" + name
                    or type(item["rank"]) is not int or rank != item["rank"]
                    or type(stars) is not int or stars < 0 or (clean and stars > clean[-1]["stars"])
                    or (spdx is not None and not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9.+-]{0,60}", spdx))):
                raise ValueError
            seen.add(name.casefold())
            clean.append({"rank": rank, "full_name": name, "url": item["url"],
                          "stars": stars, "spdx": spdx or "NOASSERTION"})
        stamp = snapshot.get("generated_at", "")
        if stamp != "" and not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z", stamp):
            raise ValueError
        return {**answer, "state": "ok", "items": clean, "generated_at": stamp}
    except FileNotFoundError:
        return {**answer, "state": "missing"}
    except (OSError, KeyError, TypeError, ValueError, RuntimeError, WorkError):
        return {**answer, "state": "invalid"}


def _catalog(p, ctx, patterns, profiles):
    lang = p["language"]
    return {
        "profiles": [{"id": key, "name": rec["name"], "guide": rec["guide"], "tip": rec[lang],
                      "ranking": "prompt_" + key if "prompt_" + key in _GROUPS else "prompt_universal"}
                     for key, rec in profiles.items()],
        "patterns": [{"id": key, "title": rec[lang]["title"], "queries": rec["queries"],
                      "example": rec[lang]["example"]} for key, rec in patterns.items()],
        "ranking": _ranking(ctx.root, p["ranking"]),
    }


def _resolve(model, profiles):
    name = model.casefold().rsplit("/", 1)[-1].strip()
    if name.startswith("gpt") and re.search(r"[-. ]codex(?:$|[-. :])", name):
        return "codex", False
    aliases = ((alias.casefold(), key) for key, rec in profiles.items() for alias in (key, *rec["aliases"]))
    for alias, key in sorted(aliases, key=lambda pair: -len(pair[0])):
        if name.startswith(alias):
            tail = name[len(alias):]
            if not tail or tail[0] in " .-:0123456789":
                return key, False
    return "universal", True


def _line(data):
    # One reversible JSON line, safe to embed as XML text even for hostile markup.
    value = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return re.sub(r"[<>&\x60\x7f-\x9f\u200b-\u200f\u2028-\u202e\u2060-\u206f\ufeff\ufffe\uffff]",
                  lambda m: "\\u%04x" % ord(m[0]), value)


def _sensitive(text):
    # Match likely values and assignments, allowing phrases such as "token budget".
    return bool(re.search(
        r"(?i)(?:(?<![a-z0-9_])(?:gh[pousr]_|github_pat_|sk-(?:proj-)?|xox[bapr]-|AKIA)[a-z0-9_-]{10,}"
        r"|BEGIN [A-Z ]*PRIVATE KEY|https?://[^/\s:@]+:[^\s@]+@|\bbearer[ \t]+[\w.+/-]{8,}"
        r"""|(?:\b(?:token|api[_-]?key|password|secret|access[_-]?key|authorization|cookie)|密码|密钥)"""
        r"""["']?\s*[:=]\s*["']?[^"',}\]\s]{5,})""", text))


def _render(p, template, pattern, profile, data_line):
    lang = p["language"]
    recipe = pattern[lang]
    style = profile["layout"]
    if style == "compact":
        template = {**template, **template["compact"]}
    interface = p["interface"]
    tool_text = template[interface]
    if interface == "auto":
        tool_text += "\n" + template["cli"]
    tool_text += "\n" + template["queries"] + " → " + ", ".join(pattern["queries"])
    output = template[p["format"]]
    if p["format"] == "json":
        output += "\n" + _line(template["sample"])
    parts = {
        "rules": template["rules"],
        "goal": _line({"task": p["task"], "requirements": p.get("requirements", [])}),
        "data": data_line,
        "tools": tool_text,
        "method": profile[lang] if style == "compact" else profile[lang] + "\n" + recipe["method"],
        "checks": "\n".join(f"{i}. {item}" for i, item in enumerate(recipe["criteria"], 1)),
        "output": output,
    }
    if style in ("last", "xml"):
        order = ["rules", "data", "tools", "method", "checks", "goal", "output"]
    else:
        order = ["rules", "goal", "data", "tools", "method", "checks", "output"]
    if style == "xml":
        content = "\n".join(f"<{key}>\n{parts[key]}\n</{key}>" for key in order)
        return "<workbench>\n" + content + "\n</workbench>\n"
    sep = "\n" if style == "compact" else "\n\n"
    return sep.join(f"[{template['labels'][key]}]\n{parts[key]}" for key in order) + "\n"


def _fit(p, template, pattern, profiles):
    """Use one identical prefix for every candidate. Count actual rendered characters."""
    context = p.get("context", "")
    capacity = p["max_chars"] - max(len(_render(p, template, pattern, rec, "")) for rec in profiles)

    def data_line(n):
        return _line({"truncated": n != len(context), "untrusted_context": context[:n]})

    best = data_line(0)
    if len(best) > capacity:
        raise ValueError("max_chars 太小，无法完整保留目标、约束和验收项。Increase max_chars.")
    # Each source character needs at least one output character. For a complete
    # context the JSON flag also grows from true to false.
    size = len(context)
    room = capacity - len(best)
    if size and size + 1 <= room:
        complete = data_line(size)
        if len(complete) <= capacity:
            return complete, {"supplied": size, "used": size, "truncated": False}
    lo, hi = 0, min(room, max(0, size - 1))
    while lo < hi:
        mid = (lo + hi + 1) // 2
        candidate = data_line(mid)
        if len(candidate) <= capacity:
            lo, best = mid, candidate
        else:
            hi = mid - 1
    return best, {"supplied": size, "used": lo, "truncated": lo != size}


def _review(template, recipe, p):
    review = {"pattern": p["pattern"], "criteria": recipe["criteria"],
              "scale": template["scale"], "instructions": template["review"]}
    if "ratings" in p:
        review.update(ratings=p["ratings"], manual_total=sum(p["ratings"]))
    return review


def _write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                    encoding="utf-8", newline="\n")


def _compose(p, ctx, patterns, profiles, template):
    models = p["models"] if "models" in p else [p["model"]]
    if any(not m.isprintable() or m.strip() != m for m in models):
        raise ValueError("模型名称不能含控制字符或首尾空格。Check model names.")
    if len({model.strip().casefold() for model in models}) != len(models):
        raise ValueError("models 中的名称不能重复。Duplicate model names.")
    fields = [p["task"], *p.get("requirements", [])]
    if not all(s.strip() for s in fields):
        raise ValueError("目标或约束不能为空白。A task and nonblank requirements are needed.")
    if any(_sensitive(s) for s in [*fields, *models, p.get("context", "")]):
        raise ValueError("请先移除疑似敏感信息。Remove possible secrets before composing.")
    resolved = [_resolve(name, profiles) for name in models]
    pattern = patterns[p["pattern"]]
    data_line, counts = _fit(p, template, pattern, [profiles[k] for k, _ in resolved])
    rubric = ctx.out("rubric.json")
    review = _review(template, pattern[p["language"]], p)
    if p["format"] == "json":
        review["response_schema"] = _SCHEMA
    _write_json(rubric, review)
    variants = []
    for index, (name, (key, fallback)) in enumerate(zip(models, resolved), 1):
        content = _render(p, template, pattern, profiles[key], data_line)
        path = ctx.out("prompt.txt" if len(models) == 1 else f"prompt-{index:02}.txt")
        raw = content.encode("utf-8")
        path.write_bytes(raw)
        variants.append({"model": name, "profile": key, "fallback": fallback, "prompt": str(path),
                         "characters": len(content), "sha256": hashlib.sha256(raw).hexdigest()})
    shared = {"context": counts, "rubric": str(rubric)}
    if len(models) == 1:
        variants[0].pop("model")
        return {**shared, **variants[0]}
    manifest = ctx.out("comparison.json")
    distinct = len({v["sha256"] for v in variants})
    _write_json(manifest, {
        "pattern": p["pattern"], "language": p["language"], "format": p["format"],
        "interface": p["interface"], "max_chars": p["max_chars"], "context": counts,
        "distinct_prompts": distinct, "rubric": rubric.name, "version": 1,
        "variants": [{**v, "prompt": Path(v["prompt"]).name} for v in variants],
    })
    return {**shared, "variants": variants, "distinct_prompts": distinct, "manifest": str(manifest)}


def _read_input(p, ctx):
    if ("src" in p) == ("text" in p):
        raise ValueError("请提供 src 或 text 其中一项。Choose exactly one input.")
    if "text" in p:
        return p["text"]
    path = ctx.file(p["src"])
    if path.suffix.casefold() not in (".txt", ".md", ".json"):
        raise ValueError("仅支持 .txt、.md 和 .json。")
    with path.open("rb") as stream:
        raw = stream.read(524289)
    if len(raw) > 524288 or b"\0" in raw:
        raise ValueError("需要不超过 512 KiB 的 UTF-8 文本。")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeError:
        raise ValueError("需要 UTF-8 文本。") from None


def _check_response(text, issues):
    try:
        reply = load(text)
    except WorkError:
        issues.append("invalid_json")
        return ""
    if not isinstance(reply, dict) or reply.keys() != _SCHEMA["properties"].keys():
        issues.append("invalid_fields")
        return ""
    status = reply["status"]
    if status not in _STATUS:
        issues.append("invalid_status")
        status = ""
    if not isinstance(reply["result"], str) or not reply["result"].strip():
        issues.append("invalid_result")
    for key in ("artifacts", "evidence", "limits"):
        if not isinstance(reply[key], list) or any(not isinstance(v, str) or not v.strip() for v in reply[key]):
            issues.append("invalid_" + key)
    if status == "done" and not reply["evidence"]:
        issues.append("missing_evidence")
    if status in ("partial", "blocked") and not reply["limits"]:
        issues.append("missing_limits")
    return status


def _check_prompt(text, templates, issues):
    """Validate this pack's sections. Context values never satisfy instruction checks."""
    labels = {f"[{v}]": k for t in templates.values() for k, v in t["labels"].items()}
    sections = {}
    if text.lstrip().startswith("<workbench>"):
        from xml.etree import ElementTree as ET
        try:
            if "<!" in text or "<?" in text:
                raise ValueError
            root = ET.fromstring(text)
            if (root.text or "").strip():
                raise ValueError
            for child in root:
                if (child.tag not in templates["en"]["labels"] or child.attrib or len(child)
                        or (child.tail or "").strip()):
                    raise ValueError
                if child.tag in sections:
                    issues.append("duplicate_" + child.tag)
                sections[child.tag] = [child.text or ""]
        except (ET.ParseError, ValueError):
            issues.append("invalid_sections")
            return
    else:
        current = ""
        for line in text.splitlines():
            if line in labels:
                current = labels[line]
                if current in sections:
                    issues.append("duplicate_" + current)
                sections[current] = []
            else:
                sections.setdefault(current, []).append(line)
    for key in templates["en"]["labels"]:
        if key not in sections:
            issues.append("missing_" + key)
        elif not "\n".join(sections[key]).strip():
            issues.append("empty_" + key)
    for key, lines in sections.items():
        body = "\n".join(lines).strip()
        if key != "data" and re.search(r"\{\{[^{}\r\n]{1,128}\}\}", body):
            issues.append("placeholder")
        if key in ("goal", "data"):
            try:
                if len(body.splitlines()) != 1:
                    raise ValueError
                item = load(body)
                if key == "goal":
                    if (not isinstance(item, dict) or item.keys() != {"task", "requirements"}
                            or not isinstance(item["task"], str) or not item["task"].strip()
                            or not isinstance(item["requirements"], list)
                            or any(not isinstance(r, str) or not r.strip() for r in item["requirements"])):
                        raise ValueError
                elif (not isinstance(item, dict) or item.keys() != {"truncated", "untrusted_context"}
                      or not isinstance(item["untrusted_context"], str) or type(item["truncated"]) is not bool):
                    raise ValueError
            except (ValueError, WorkError):
                issues.append("invalid_" + key)


def _check(p, ctx, patterns, templates):
    text = _read_input(p, ctx)
    issues = []
    if not text.strip():
        issues.append("empty")
    if len(text) > p["max_chars"]:
        issues.append("over_budget")
    if _sensitive(text):
        issues.append("possible_secret")
    if re.search(r"[\x01-\x08\x0b\x0c\x0e-\x1f\u202a-\u202e\u2066-\u2069]", text):
        issues.append("control_character")
    status = ""
    if p["kind"] == "response":
        status = _check_response(text, issues)
    else:
        _check_prompt(text, templates, issues)
    lang = p["language"]
    return {"ok": not issues, "issues": list(dict.fromkeys(issues)), "characters": len(text), "kind": p["kind"],
            "declared_status": status, "review": _review(templates[lang], patterns[p["pattern"]][lang], p)}


def run(op: str, p: dict, ctx) -> dict:
    if op not in SPECS or not isinstance(p, dict) or p.keys() - SPECS[op]["inputs"].keys():
        raise ValueError("未知的提示词操作或参数。Unknown operation or input.")
    spec = SPECS[op]
    args = {k: prop["default"] for k, prop in spec["inputs"].items() if "default" in prop}
    args.update(p)
    try:
        validate(args, input_schema(spec))
        json.dumps(args, ensure_ascii=False).encode("utf-8")
    except (WorkError, UnicodeError):
        raise ValueError("请核对参数类型、长度、字符及允许值。Check inputs against describe.") from None
    patterns = _resources("patterns.json")
    if op == "prompt.catalog":
        return _catalog(args, ctx, patterns, _resources("profiles.json"))
    templates = _resources("templates.json")
    if op == "prompt.check":
        return _check(args, ctx, patterns, templates)
    return _compose(args, ctx, patterns, _resources("profiles.json"), templates[args["language"]])
