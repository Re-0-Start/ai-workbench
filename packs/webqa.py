"""Offline checks for public, static web roots and compiled WebView front ends."""

import base64
import json
import os
import re
import stat
import subprocess
import tempfile
from html import escape
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

__all__ = ["SPECS", "run"]

_SRC = {"type": "string", "format": "directory", "minLength": 1,
        "description": "工作区内的静态站点发布目录，只放公开页面与资源 / local public web root"}
_VIEWS = [{"width": 390, "height": 844, "mobile": True}, {"width": 1366, "height": 768}]
_ACTIONS = ["click", "fill", "press", "visible", "contains_text"]
_SELECTOR = r'^(?:[a-zA-Z][a-zA-Z0-9-]*|[.#][a-zA-Z_][a-zA-Z0-9_-]*|\[data-testid="[a-zA-Z0-9_-]+"\])$'
_OUTPUTS = ["report", "summary", "passed", "errors", "warnings"]
SPECS = {
    "webqa.static": {
        "summary": "离线检查 HTML 标记、锚点、站内链接与 CSS 资源 / static site audit",
        "engine": "Python HTMLParser + local file index",
        "tags": ["网页", "静态分析", "断链", "前端", "HTML", "CSS", "links", "assets"],
        "inputs": {"src": _SRC}, "required": ["src"],
        "outputs": _OUTPUTS + ["pages"], "requires": [], "example": {"src": "site"},
    },
    "webqa.browser": {
        "summary": "本地浏览器交互、响应式截图、溢出和无障碍检查 / browser QA",
        "engine": "Chrome + Playwright Core + axe-core",
        "tags": ["网页", "前端", "截图", "断言", "无障碍", "移动端", "WebView",
                 "Playwright", "accessibility", "responsive", "overflow", "axe"],
        "trusted_input": True,
        "inputs": {
            "src": _SRC,
            "entry": {"type": "string", "minLength": 1, "maxLength": 256,
                      "default": "index.html", "description": "站内 HTML 相对路径，用 / 分隔"},
            "viewports": {"type": "array", "minItems": 1, "maxItems": 4, "default": _VIEWS,
                          "items": {"type": "object", "required": ["width", "height"],
                                    "additionalProperties": False, "properties": {
                                        "width": {"type": "integer", "minimum": 240, "maximum": 1920},
                                        "height": {"type": "integer", "minimum": 240, "maximum": 1440},
                                        "mobile": {"type": "boolean", "description": "启用移动布局视口和触摸模拟"}}}},
            "color_scheme": {"type": "string", "enum": ["light", "dark"], "default": "light"},
            "settle_ms": {"type": "integer", "minimum": 0, "maximum": 2000, "default": 120,
                          "description": "页面加载与操作完成后的短暂等待，单位为毫秒"},
            "steps": {"type": "array", "minItems": 0, "maxItems": 10, "default": [],
                      "description": "按序点击、输入、按键或断言，失败后停止操作并保留现场",
                      "items": {"type": "object", "required": ["action", "selector"],
                                "additionalProperties": False, "properties": {
                                    "action": {"type": "string", "enum": _ACTIONS},
                                    "selector": {"type": "string", "pattern": _SELECTOR,
                                                 "maxLength": 100, "description": '#id、.class、标签或 [data-testid="id"]'},
                                    "value": {"type": "string", "maxLength": 240,
                                              "description": "fill、press、contains_text 的测试数据"}}}},
        },
        "required": ["src"], "outputs": _OUTPUTS + ["screenshots"],
        "requires": ["tool:node", "tool:browser", "js:playwright-core", "js:axe-core"],
        "example": {"src": "site", "steps": [
            {"action": "click", "selector": "#count"},
            {"action": "contains_text", "selector": "#result", "value": "1"}]},
    },
}

_MIB = 1024 * 1024
_HTML = {".htm", ".html"}
_PUBLIC = _HTML | {".css", ".js", ".mjs", ".json", ".webmanifest", ".png", ".jpg", ".jpeg",
                   ".webp", ".avif", ".svg", ".gif", ".ico", ".woff", ".woff2", ".ttf",
                   ".otf", ".mp3", ".wav", ".ogg", ".mp4", ".webm", ".vtt"}
_PRIVATE = {"node_modules", "__pycache__", "vendor", "vendor_js", "aiwb-output", "package.json",
            "package-lock.json", "tsconfig.json", "credentials.json", "secrets.json",
            "token.json", "cookies", "cookies.sqlite", "login data", "ntuser.dat",
            "id_rsa", "id_ed25519"}


def _inventory(ctx, src):
    """Resolve names only once. Neither an HTML URL nor a browser request becomes a local path."""
    root = ctx.directory(src).resolve(strict=True)
    workspace = ctx.workspace.resolve()
    if not root.is_relative_to(workspace) or root.is_relative_to(ctx.output.resolve()):
        raise ValueError("请选择工作区内的站点发布目录")
    files = {}
    pending = [root]
    seen = 0
    while pending:
        with os.scandir(pending.pop()) as entries:
            for item in entries:
                seen += 1
                if seen > 4096:
                    raise ValueError("发布目录超过 4096 个目录项，请缩小范围")
                lower = item.name.casefold()
                if (lower.startswith(".") or lower in _PRIVATE or
                        lower.endswith((".pem", ".key", ".pfx", ".kdbx", ".p12"))):
                    continue
                # On Windows DirEntry.stat() reports st_nlink=0 even for regular files.
                meta = os.stat(item.path, follow_symlinks=False)
                if stat.S_ISLNK(meta.st_mode) or getattr(meta, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                    continue
                path = Path(item.path)
                if path == ctx.output or not path.resolve(strict=True).is_relative_to(root):
                    continue
                name = path.relative_to(root).as_posix()
                if len(name) > 512 or any(c in name for c in "\\:?#\r\n"):
                    continue
                if stat.S_ISDIR(meta.st_mode):
                    pending.append(path)
                elif stat.S_ISREG(meta.st_mode) and meta.st_nlink == 1:
                    files[name] = ctx.file(path.relative_to(workspace).as_posix()) if path.suffix.lower() in _PUBLIC else path
    if not any(path.suffix.lower() in _HTML for path in files.values()):
        raise ValueError("站点目录内没有可用的 HTML 文件")
    return dict(sorted(files.items()))


def _read(path, bound):
    before = path.stat(follow_symlinks=False)
    if not stat.S_ISREG(before.st_mode) or path.resolve(strict=True) != path:
        raise ValueError("站点路径发生变更，请重新测试")
    if before.st_size > bound:
        raise ValueError("站点文件超出容量上限，详见 webqa 文档")
    with path.open("rb") as stream:
        current = os.fstat(stream.fileno())
        if current.st_nlink != 1 or not os.path.samestat(before, current):
            raise ValueError("站点文件发生变更，请重新测试")
        raw = stream.read(bound + 1)
    if len(raw) > bound:
        raise ValueError("站点文件超出容量上限")
    return raw


_CSS = re.compile(
    r"""/\*.*?(?:\*/|\Z)|(?:\burl\(\s*|@import\s+(?=["']))(?:"([^"]*)"|'([^']*)'|([^\s;"')]+))"""
    r"""|"(?:\\.|[^"\\])*(?:"|\Z)|'(?:\\.|[^'\\])*(?:'|\Z)""",
    re.I | re.S,
)
_SRCSET = re.compile(r"(data:\S+|[^\s,]+)(?:\s+[^,]*)?", re.I)


class _Markup(HTMLParser):
    def __init__(self, name, audit):
        super().__init__()
        self.name = name
        self.audit = audit
        self.ids = set()
        self.anchors = set()
        self.lang = self.title = self.h1 = False
        self.in_title = self.in_style = False
        self.svg_depth = 0
        self.base = None

    def issue(self, code, message, line=1, severity="error", target=""):
        self.audit[severity + "s"] += 1
        if len(self.audit["issues"]) < 500:
            entry = {"file": self.name, "line": line, "code": code,
                     "severity": severity, "message": message}
            if target:
                entry["target"] = target.partition("?")[0][:240]
            self.audit["issues"].append(entry)

    def ref(self, value, line, anchor=False):
        if not value.strip():
            if not anchor:
                self.issue("empty-url", "填写资源路径或移除空属性", line)
            return
        refs = self.audit["_refs"]
        if len(refs) >= 20000:
            raise ValueError("站点引用超过 20000 条，请缩小范围")
        refs.append((self, line, value.strip(), anchor))

    def css(self, text, line):
        start = 0
        for match in _CSS.finditer(text):
            if match.lastindex:
                line += text.count("\n", start, match.start())
                start = match.start()
                self.ref(match.group(match.lastindex), line)

    def handle_starttag(self, tag, attrs):
        line = self.getpos()[0]
        attr = {key: val or "" for key, val in reversed(attrs)}
        if len(attrs) != len(attr):
            self.issue("duplicate-attribute", "删除同一标签中的重复属性", line)
        if attr.get("id"):
            if attr["id"] in self.ids:
                self.issue("duplicate-id", "为元素分配唯一的 id", line)
            self.ids.add(attr["id"])
        if tag == "html":
            self.lang = bool(attr.get("lang", "").strip())
        elif tag == "svg":
            self.svg_depth += 1
        elif tag == "title" and not self.svg_depth:
            self.in_title = True
        elif tag == "style":
            self.in_style = True
        elif tag == "h1":
            self.h1 = True
        elif tag == "a" and attr.get("name"):
            self.anchors.add(attr["name"])
        elif tag == "img" and "alt" not in attr:
            self.issue("missing-alt", '补充图片替代文本，装饰图可使用 alt=""', line)
        if tag == "base" and "href" in attr and self.base is None:
            self.base = (attr["href"], line)
        if tag in {"a", "area", "link", "use"} and "href" in attr:
            self.ref(attr["href"], line, tag in {"a", "area"})
        for key in ("src", "poster", "action") + (("data",) if tag == "object" else ()):
            if key in attr:
                self.ref(attr[key], line, key == "action")
        if "formaction" in attr:
            kind = attr.get("type", "").lower()
            if ((tag == "button" and kind in ("", "submit"))
                    or (tag == "input" and kind in ("submit", "image"))):
                self.ref(attr["formaction"], line, anchor=True)
        for match in _SRCSET.finditer(attr.get("srcset", "")):
            self.ref(match[1], line)
        self.css(attr.get("style", ""), line)

    def handle_endtag(self, tag):
        if tag == "svg":
            self.svg_depth = max(0, self.svg_depth - 1)
        elif tag == "title":
            self.in_title = False
        elif tag == "style":
            self.in_style = False

    def handle_data(self, text):
        if self.in_title and text.strip():
            self.title = True
        if self.in_style:
            self.css(text, self.getpos()[0])

    def inspect(self, text):
        self.feed(text)
        self.close()
        if not self.title:
            self.issue("missing-title", "设置非空的页面标题 title")
        if not self.lang:
            self.issue("missing-lang", "在 html 元素上标明页面语言 lang")
        if not self.h1:
            self.issue("missing-h1", "确认页面是否需要一级标题", severity="warning")


def _resolve(base, value):
    """A virtual POSIX root, never the host filesystem. Reject attempts above its boundary."""
    if len(value) > 4096 and not value.lower().startswith("data:"):
        raise ValueError
    parts = urlsplit(value)
    if parts.scheme in {"http", "https"} or (not parts.scheme and parts.netloc) or base is None:
        return None, ""
    if parts.scheme in {"data", "mailto", "tel", "blob"}:
        return "", ""
    if parts.scheme:
        raise ValueError
    path = unquote(parts.path, errors="strict")
    if any(c in path for c in "\\:\0\r\n") or path.startswith("//"):
        raise ValueError
    fragment = unquote(parts.fragment, errors="strict")
    if not path:
        return base, fragment
    stack = [] if path.startswith("/") else base.lstrip("/").split("/")[:-1]
    for part in path.split("/"):
        if part == "..":
            if not stack:
                raise ValueError
            stack.pop()
        elif part and part != ".":
            stack.append(part)
    if path.split("/")[-1] in ("", ".", ".."):
        stack.append("")
    return "/".join(stack) or "/", fragment


def _static(files):
    report = {"errors": 0, "warnings": 0, "issues": [], "_refs": [],
              "pages": 0, "external_skipped": 0, "local_checked": 0}
    pages = {}
    budget = 16 * _MIB
    for name, path in files.items():
        suffix = path.suffix.lower()
        if suffix not in _HTML | {".css"}:
            continue
        raw = _read(path, min(budget, 2 * _MIB))
        budget -= len(raw)
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise ValueError("HTML 和 CSS 请使用 UTF-8 编码") from None
        doc = _Markup(name, report)
        if suffix == ".css":
            doc.css(text, 1)
            continue
        pages[name] = doc
        doc.inspect(text)
        if doc.base:
            value, line = doc.base
            try:
                doc.base, _ = _resolve(name, value)
                if doc.base == "":
                    raise ValueError
            except ValueError:
                doc.issue("unsafe-reference", "将 base 改为站内路径", line)
                doc.base = name
        else:
            doc.base = name
    report["pages"] = len(pages)
    casefolded = {key.casefold(): key for key in files}
    for doc, line, value, anchor in report.pop("_refs"):
        try:
            target, fragment = _resolve(doc.base if doc.name in pages else doc.name, value)
        except ValueError:
            doc.issue("unsafe-reference", "移除不适用的协议或越过站点边界的路径", line)
            continue
        if target is None:
            report["external_skipped"] += 1
            continue
        if not target:
            continue
        report["local_checked"] += 1
        target = target.lstrip("/")
        if target not in files and (not target or target.endswith("/") or target + "/index.html" in files):
            target = (target.rstrip("/") + "/" if target else "") + "index.html"
        if target not in files:
            real = casefolded.get(target.casefold())
            if real:
                doc.issue("case-mismatch", "按磁盘上的大小写修正路径", line, target=real)
            else:
                doc.issue("missing-file", "检查资源路径或补齐发布文件", line, target=target)
        elif anchor and target in pages and fragment and fragment.lower() != "top":
            page = pages[target]
            if fragment not in page.ids and fragment not in page.anchors:
                label = fragment if re.fullmatch(r"[\w.:-]{1,80}", fragment) else "…"
                doc.issue("missing-fragment", "确认目标页是否存在对应锚点", line, target=target + "#" + label)
    report["truncated"] = len(report["issues"]) < report["errors"] + report["warnings"]
    return report


def _browser_options(p, files):
    entry = p.get("entry", "index.html")
    if not isinstance(entry, str) or len(entry) > 256 or entry not in files or files[entry].suffix.lower() not in _HTML:
        raise ValueError("entry 必须是站点内现有的 HTML 相对路径")
    views = p.get("viewports", _VIEWS)
    if not isinstance(views, list) or not 1 <= len(views) <= 4:
        raise ValueError("需要 1 到 4 个视口")
    for view in views:
        if (not isinstance(view, dict) or set(view) - {"mobile"} != {"width", "height"}
                or type(view.get("mobile", False)) is not bool
                or type(view["width"]) is not int or not 240 <= view["width"] <= 1920
                or type(view["height"]) is not int or not 240 <= view["height"] <= 1440):
            raise ValueError("视口宽度 240–1920，高度 240–1440")
    scheme = p.get("color_scheme", "light")
    delay = p.get("settle_ms", 120)
    if scheme not in ("light", "dark") or type(delay) is not int or not 0 <= delay <= 2000:
        raise ValueError("无效的颜色模式或等待时间")
    steps = p.get("steps", [])
    if not isinstance(steps, list) or len(steps) > 10:
        raise ValueError("最多允许 10 个操作")
    for step in steps:
        if (not isinstance(step, dict) or set(step) - {"action", "selector", "value"}
                or step.get("action") not in _ACTIONS or not isinstance(step.get("selector"), str)
                or len(step["selector"]) > 100 or not re.fullmatch(_SELECTOR, step["selector"])):
            raise ValueError("操作或选择器超出允许范围")
        action = step["action"]
        value = step.get("value")
        if action in ("press", "fill", "contains_text"):
            if not isinstance(value, str) or len(value) > 240 or (action != "fill" and not value.strip()):
                raise ValueError("请为该操作提供有效的测试值")
            if action == "press" and value not in ("Enter", "Tab", "Space", "Escape", "ArrowUp",
                                                   "ArrowDown", "ArrowLeft", "ArrowRight"):
                raise ValueError("该按键不在允许的按键列表中")
        elif "value" in step:
            raise ValueError("此操作不需要 value")
    return {"entry": entry, "viewports": views, "colorScheme": scheme, "delay": delay, "steps": steps}


def _browser(ctx, p, files):
    cfg = _browser_options(p, files)
    node = ctx.tool("node")
    cfg["browser"] = str(ctx.tool("browser"))
    script = ctx.root / "resources" / "webqa" / "runner.cjs"
    modules = ctx.root / "vendor_js" / "node_modules"
    if not all(file.is_file() for file in (script, modules / "playwright-core" / "package.json",
                                           modules / "axe-core" / "axe.min.js")):
        raise RuntimeError("缺少 webqa 浏览器组件、playwright-core 或 axe-core")

    # Transfer a bounded, immutable snapshot. The browser has no filesystem server.
    assets = {}
    budget = 32 * _MIB
    for name, path in files.items():
        if path.suffix.lower() in _PUBLIC:
            raw = _read(path, min(budget, 8 * _MIB))
            budget -= len(raw)
            assets[name] = base64.b64encode(raw).decode("ascii")
    shots = [ctx.out(f"viewport-{n}-{v['width']}x{v['height']}.png")
             for n, v in enumerate(cfg["viewports"], 1)]
    cfg["shots"] = [str(s) for s in shots]
    env = {k: v for k, v in os.environ.items()
           if k.upper() in {"SYSTEMROOT", "WINDIR", "COMSPEC", "SYSTEMDRIVE", "LANG", "LC_ALL"}}
    with tempfile.TemporaryDirectory(dir=ctx.output, prefix="browser-") as scratch:
        # Chrome requires its Playwright profile to be separate from default app data.
        profile = Path(scratch) / "user"
        local = profile / "AppData" / "Local"
        roaming = profile / "AppData" / "Roaming"
        local.mkdir(parents=True)
        roaming.mkdir()
        env.update(TEMP=scratch, TMP=scratch, TMPDIR=scratch, HOME=str(profile),
                   USERPROFILE=str(profile), APPDATA=str(roaming), LOCALAPPDATA=str(local))
        try:
            proc = subprocess.run(
                [str(node), "--max-old-space-size=384", str(script)],
                input=json.dumps({"cfg": cfg, "assets": assets}, ensure_ascii=False).encode("utf-8"),
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=script.parent, env=env,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), shell=False, timeout=105,
            )
        except subprocess.TimeoutExpired:
            raise RuntimeError("浏览器测试超时，请减少视口、页面内容或操作数量") from None
    if proc.returncode:
        reason = {2: "请检查本地 Chrome 和 Playwright 是否兼容",
                  3: "页面无法完成加载、测量或截图，请检查入口和页面脚本",
                  4: "浏览器超时，请缩小测试范围"}.get(proc.returncode, "请检查离线浏览器组件")
        raise RuntimeError("浏览器测试失败，" + reason)
    data = json.loads(proc.stdout)
    if len(data["views"]) != len(shots) or not all(s.is_file() for s in shots):
        raise RuntimeError("浏览器测试未生成完整的截图")
    for view, shot in zip(data["views"], shots):
        view["screenshot"] = shot.name
    data["entry"] = cfg["entry"]
    data["color_scheme"] = cfg["colorScheme"]
    data["errors"] = sum(len(v["errors"]) for v in data["views"])
    data["warnings"] = sum(len(v["axe"]["needs_review"]) for v in data["views"])
    return data, cfg["shots"]


def _summary(data):
    """Portable report without scripts, remote assets or raw HTML from the inspected page."""
    def safe(value):
        return escape(str(value), quote=True)

    status = "自动检查通过" if data["passed"] else "发现问题"
    body = [f'<h1>{status}</h1><p>{data["errors"]} 项错误 · {data["warnings"]} 项提醒</p>']
    if "issues" in data:
        body.append(f'<p>检查 {data["pages"]} 个页面、{data["local_checked"]} 个本地引用，'
                    f'跳过 {data["external_skipped"]} 个外部引用。静态检查不运行页面脚本。</p>')
        if data["truncated"]:
            body.append("<p>下表只列前 500 项。</p>")
        body.append("<table><tr><th>文件与行号</th><th>级别和规则</th><th>建议</th><th>目标</th></tr>")
        for issue in data["issues"]:
            body.append(f'<tr><td>{safe(issue["file"])} · {issue["line"]}</td>'
                        f'<td>{issue["severity"]} · {issue["code"]}</td>'
                        f'<td>{safe(issue["message"])}</td><td>{safe(issue.get("target", ""))}</td></tr>')
        body.append("</table>")
    else:
        body.append(f'<p>{safe(data["entry"])} · Chrome {safe(data["browser"])} · {data["color_scheme"]}</p>')
        for view in data["views"]:
            axe = view["axe"]
            body.append(f'<h2>{view["width"]} × {view["height"]}</h2>'
                        f'<p>横向溢出 {view["layout"]["overflow_px"]} px · '
                        f'axe 通过 {axe["passed_rules"]} 条 · 需复核 {len(axe["needs_review"])} 条</p>')
            for err in view["errors"]:
                body.append(f'<p><b>{safe(err["code"])}</b>　{safe(err["message"])}</p>')
            for item in view["steps"]:
                body.append(f'<p>{safe(item["status"])} · {safe(item["action"])} '
                            f'<code>{safe(item["selector"])}</code></p>')
            for rule in axe["violations"]:
                body.append(f'<p><b>{safe(rule["id"])}</b> · {safe(rule["help"])} '
                            f'({rule["count"]})<br><code>{safe(", ".join(rule["targets"]))}</code></p>')
            if view["requests"]["missing"]:
                body.append('<p>缺失资源　' + safe(", ".join(view["requests"]["missing"])) + '</p>')
            body.append(f'<img loading="lazy" alt="当前视口测试结束时的页面" src="{safe(view["screenshot"])}">')
        body.append("<p>请结合 JSON 明细复核，并用键盘和读屏软件完成人工测试。</p>")
    return ('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; '
            'style-src \'unsafe-inline\'; img-src \'self\'">'
            '<title>Web QA 本地检查</title><style>'
            'body{max-width:1080px;padding:24px;margin:auto;color:#162e43;font:16px/1.6 system-ui;overflow-wrap:anywhere}'
            'h2{border-top:2px solid #0c695c;padding-top:16px}table{width:100%;border-collapse:collapse}'
            'th,td{border:1px solid #bdcbd4;padding:8px;text-align:left}th{background:#eef7f7}'
            'img{max-width:100%;height:auto;border:1px solid #bdcbd4}b{color:#a03018}'
            '</style></head><body><main>' + "".join(body) + "</main></body></html>")


def run(op: str, p: dict, ctx) -> dict:
    if op not in SPECS or set(p) - set(SPECS[op]["inputs"]):
        raise ValueError("未知的网页检查操作或参数")
    files = _inventory(ctx, p["src"])
    if op == "webqa.static":
        data = _static(files)
        extra = {"pages": data["pages"]}
    else:
        data, shots = _browser(ctx, p, files)
        extra = {"screenshots": shots}
    data.update(operation=op, passed=data["errors"] == 0)
    report = ctx.out("webqa.json")
    summary = ctx.out("webqa.html")
    report.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    summary.write_text(_summary(data), encoding="utf-8")
    return {"report": str(report), "summary": str(summary), "passed": data["passed"],
            "errors": data["errors"], "warnings": data["warnings"], **extra}
