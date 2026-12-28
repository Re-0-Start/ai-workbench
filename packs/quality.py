"""Offline source quality tools. Project files are read as passive UTF-8 data."""
from __future__ import annotations

import difflib
import json
import os
import stat
import subprocess
import sys
import threading
from collections import Counter
from pathlib import Path

__all__ = ["SPECS", "run"]

_PY = {".py", ".pyi"}
_PARSERS = {
    ".js": "babel", ".cjs": "babel", ".mjs": "babel", ".jsx": "babel",
    ".ts": "typescript", ".tsx": "typescript", ".mts": "typescript", ".cts": "typescript",
    ".json": "json", ".jsonc": "jsonc", ".json5": "json5",
    ".css": "css", ".scss": "scss", ".less": "less", ".vue": "vue",
    ".html": "html", ".htm": "html", ".md": "markdown", ".markdown": "markdown",
    ".yml": "yaml", ".yaml": "yaml", ".graphql": "graphql", ".gql": "graphql",
}
_SKIP = {"node_modules", "__pycache__", "venv", "build", "dist", "aiwb-output", "site-packages"}
_SOURCE = {"type": "string", "format": "file", "description": "UTF-8 单文件，上限 256 KiB、10000 行"}
_TARGET = {"type": "string", "enum": ["py39", "py310", "py311", "py312", "py313", "py314", "py315"],
           "default": "py313", "description": "项目支持的最低 Python 版本"}
_WIDTH = {"type": "integer", "minimum": 40, "maximum": 240, "description": "目标行宽"}
_RUFF = ["os:win32", "resource:quality/ruff/ruff.exe"]
_AST = ["resource:quality/structure.py"]
_FORMAT_OUT = ["formatted", "diff", "changed", "added_lines", "removed_lines"]
SPECS = {
    "quality.ruff_check": {
        "summary": "Python 静态代码检查与定位 / Ruff lint diagnostics", "engine": "Ruff",
        "tags": ["代码质量", "语法检查", "未用导入", "开发测试", "Python", "lint"],
        "inputs": {"src": _SOURCE, "target": _TARGET,
                   "profile": {"type": "string", "enum": ["standard", "review"], "default": "standard",
                               "description": "review 额外检查导入顺序、常见错误、简化与版本升级建议"}},
        "required": ["src"], "requires": _RUFF,
        "outputs": ["report", "clean", "counts", "findings", "total"],
        "example": {"src": "app.py", "profile": "review"},
    },
    "quality.ruff_format": {
        "summary": "Python 格式化副本与差异 / Ruff format and diff", "engine": "Ruff",
        "tags": ["Python", "代码格式化", "排版", "差异", "代码审查"],
        "inputs": {"src": _SOURCE, "target": _TARGET, "width": {**_WIDTH, "default": 88}},
        "required": ["src"], "requires": _RUFF, "outputs": _FORMAT_OUT,
        "example": {"src": "app.py", "width": 88},
    },
    "quality.prettier": {
        "summary": "前端与数据文件格式化副本及差异 / Prettier format and diff", "engine": "Prettier + Node.js",
        "tags": ["代码格式化", "JavaScript", "TypeScript", "React", "Vue", "JSON", "HTML", "CSS", "Markdown", "YAML"],
        "inputs": {"src": _SOURCE, "width": {**_WIDTH, "default": 80},
                   "indent": {"type": "integer", "minimum": 1, "maximum": 8, "default": 2},
                   "single_quote": {"type": "boolean", "default": False},
                   "semi": {"type": "boolean", "default": True}},
        "required": ["src"], "requires": ["tool:node", "resource:quality/format.cjs",
                                         "resource:quality/node_modules/prettier/index.cjs"],
        "outputs": [*_FORMAT_OUT, "parser"], "example": {"src": "App.tsx", "width": 100},
    },
    "quality.python_imports": {
        "summary": "Python 项目依赖图与循环导入 / import graph and cycles", "engine": "Python AST",
        "tags": ["依赖分析", "项目结构", "模块", "循环引用", "Graphviz", "静态分析"],
        "inputs": {"project": {"type": "string", "format": "directory",
                               "description": "Python 源文件根目录或包目录，最多 256 个 .py 文件、4 MiB"}},
        "required": ["project"], "requires": _AST,
        "outputs": ["report", "graph", "modules", "cycles", "stdlib", "external", "errors", "unresolved_count"],
        "example": {"project": "src"},
    },
    "quality.python_api_diff": {
        "summary": "比较 Python 公开函数、类和方法签名 / public API structural diff", "engine": "Python AST",
        "tags": ["接口变更", "回归检查", "版本比较", "函数签名", "代码审查"],
        "inputs": {"baseline": _SOURCE, "candidate": _SOURCE}, "required": ["baseline", "candidate"],
        "requires": _AST, "outputs": ["report", "added", "removed", "changed"],
        "example": {"baseline": "before.py", "candidate": "after.py"},
    },
}


def _read(path, allowed):
    if path.suffix.lower() not in allowed:
        raise ValueError("文件扩展名不受支持。可选 " + " ".join(sorted(allowed)))
    with path.open("rb") as stream:
        raw = stream.read(262145)
    if len(raw) > 262144:
        raise ValueError("单文件超过 256 KiB")
    try:
        text = raw.decode("utf-8")
    except UnicodeError:
        raise ValueError("请提供有效的 UTF-8 源文件") from None
    if "\0" in text or len(text.splitlines()) > 10_000:
        raise ValueError("源码含有空字符或超过 10000 行")
    return text


def _process(folder, args, content):
    """Stream through pipes, cap stdout and discard diagnostics that may quote code."""
    env = {key: os.environ[key] for key in ("SystemRoot", "WINDIR") if key in os.environ}
    env.update(RAYON_NUM_THREADS="1", NO_COLOR="1")
    limit = 8 * 1024 * 1024
    with subprocess.Popen([str(arg) for arg in args], cwd=folder, env=env,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as proc:
        result = bytearray()
        failures = []

        def send():
            try:
                with proc.stdin:
                    proc.stdin.write(content)
            except OSError:
                failures.append("stdin")

        def receive():
            try:
                result.extend(proc.stdout.read(limit + 1))
            except OSError:
                failures.append("stdout")
            if failures or len(result) > limit:
                proc.kill()

        writer, reader = threading.Thread(target=send), threading.Thread(target=receive)
        writer.start()
        reader.start()
        try:
            proc.wait(timeout=20)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            writer.join()
            reader.join()
    if len(result) > limit:
        raise ValueError("工具输出超过 8 MiB，请缩小检查范围")
    if failures:
        raise RuntimeError("工具输入或输出不完整，请检查本机运行环境")
    return proc.returncode, result.decode("utf8")


def _save(ctx, value):
    target = ctx.out("quality.json")
    target.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf8", newline="\n")
    return str(target)


def _patch_lines(text):
    # Unified diff uses LF as delimiter. Unicode separators can be part of a string.
    *lines, tail = text.split("\n")
    return [line + "\n" for line in lines] + ([tail] if tail else [])


def _formatted(ctx, original, result, suffix):
    if original.startswith("\ufeff"):
        result = "\ufeff" + result
    if len(result.encode("utf8")) > 1048576 or len(result.splitlines()) > 20000:
        raise ValueError("格式化结果超过 1 MiB 或 20000 行")
    path = ctx.out("formatted" + suffix)
    diff = ctx.out("changes.diff")
    changed = original != result
    lines, added, removed = [], 0, 0
    if changed:
        before = _patch_lines(original)
        after = _patch_lines(result)
        for index, line in enumerate(difflib.unified_diff(before, after, "a/input" + suffix, "b/input" + suffix)):
            if index >= 2:
                added += line.startswith("+")
                removed += line.startswith("-")
                if not line.endswith("\n"):
                    line += "\n\\ No newline at end of file\n"
            lines.append(line)
    path.write_bytes(result.encode("utf8"))
    diff.write_bytes("".join(lines).encode("utf8"))
    return {"formatted": str(path), "diff": str(diff), "changed": changed,
            "added_lines": added, "removed_lines": removed}


def _ruff(folder, op, p, ctx):
    src = ctx.file(p["src"])
    source = _read(src, _PY)
    suffix = src.suffix.lower()
    name = "__init__" if src.stem == "__init__" else "input"
    check = op == "quality.ruff_check"
    target, width = p.get("target", "py313"), p.get("width", 88)
    if target not in _TARGET["enum"] or type(width) is not int or not 40 <= width <= 240:
        raise ValueError("无效的 Python 目标版本或行宽")
    args = [folder / "ruff/ruff.exe", "check" if check else "format", "--isolated", "--no-cache",
            "--no-respect-gitignore", "--no-preview", "--target-version", target,
            "--stdin-filename", name + suffix]
    if check:
        rules = "E4,E7,E9,F" + (",I,B,UP,C4,SIM" if p.get("profile") == "review" else "")
        args.extend(["--no-fix", "--output-format", "json-lines", "--select", rules])
    else:
        args.extend(["--line-length", width])
    code, output = _process(folder, [*args, "-"], source.removeprefix("\ufeff").encode())
    if not check:
        if code:
            raise ValueError("Ruff 无法格式化，请先用 quality.ruff_check 定位语法问题")
        return _formatted(ctx, source, output, suffix)
    if code not in (0, 1):
        raise RuntimeError("Ruff 检查失败，请检查输入格式和随附的程序")
    findings = []
    for raw in output.split("\n"):
        if not raw:
            continue
        entry = json.loads(raw)
        loc = entry["location"]
        findings.append({"code": entry["code"], "line": loc["row"], "column": loc["column"],
                         "rule": entry["name"], "fix_available": bool(entry.get("fix"))})
    if code and not findings:
        raise RuntimeError("Ruff 未返回可读取的诊断信息")
    counts = dict(sorted(Counter(item["code"] for item in findings).items()))
    result = {"clean": not findings, "counts": counts, "total": len(findings)}
    report = _save(ctx, {**result, "findings": findings})
    return {**result, "report": report, "findings": findings[:100]}


def _prettier(folder, p, ctx):
    src = ctx.file(p["src"])
    source = _read(src, _PARSERS)
    suffix = src.suffix.lower()
    parser = _PARSERS[suffix]
    payload = {"source": source.removeprefix("\ufeff"), "parser": parser, "suffix": suffix,
               "width": p.get("width", 80), "indent": p.get("indent", 2),
               "single": p.get("single_quote", False), "semi": p.get("semi", True)}
    args = [ctx.tool("node"), "--max-old-space-size=192", folder / "format.cjs"]
    code, output = _process(folder, args, json.dumps(payload, ensure_ascii=False).encode())
    if code == 3:
        raise ValueError("格式化结果超过 1 MiB")
    if code == 2:
        loc = json.loads(output or "{}")
        hint = f"（第 {loc['line']} 行，第 {loc['column']} 列）" if loc else ""
        raise ValueError(f"Prettier 无法解析文件{hint}，请检查语法和扩展名")
    if code:
        raise RuntimeError("Prettier 运行失败，请检查 Node.js 和模块资源")
    return {**_formatted(ctx, source, output, suffix), "parser": parser}


def _files(ctx, folder):
    package = (folder / "__init__.py").is_file()
    if package and not folder.name.isidentifier():
        raise ValueError("包目录名应为有效的 Python 标识符")
    base = folder.parent if package else folder
    pending, rows, names = [folder], [], set()
    entries, total = 0, 0
    while pending:
        current = pending.pop()
        with os.scandir(current) as items:
            for item in items:
                entries += 1
                if entries > 8192:
                    raise ValueError("目录条目超过 8192，请选择更小的源目录")
                if item.name.startswith(".") or item.name.casefold() in _SKIP or item.is_symlink():
                    continue
                info = item.stat(follow_symlinks=False)
                if getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                    continue
                path = Path(item.path)
                if stat.S_ISDIR(info.st_mode) and item.name.isidentifier():
                    pending.append(path)
                    continue
                if not stat.S_ISREG(info.st_mode) or path.suffix != ".py" or not path.stem.isidentifier():
                    continue
                if len(rows) >= 256:
                    raise ValueError("模块数超过 256，请选择更小的源目录")
                relative = path.relative_to(base)
                init = path.stem == "__init__"
                name = ".".join(relative.parts[:-1] if init else relative.with_suffix("").parts)
                if not name or len(name) > 256 or name in names:
                    raise ValueError("无法唯一确定模块名称，或模块名超过 256 字符")
                names.add(name)
                verified = ctx.file(str(path))
                if not verified.is_relative_to(folder):
                    raise ValueError("源码路径超出指定目录")
                text = _read(verified, _PY)
                total += len(text.encode())
                if total > 4194304:
                    raise ValueError("项目源码超过 4 MiB，请选择更小的源目录")
                rows.append({"module": name, "package": init, "file": path.relative_to(folder).as_posix(),
                             "source": text.removeprefix("\ufeff")})
    if not rows:
        raise ValueError("未找到可分析的 Python 模块")
    return sorted(rows, key=lambda row: row["module"])


def _structure(folder, op, p, ctx):
    imports = op == "quality.python_imports"
    if imports:
        request = {"mode": "imports", "files": _files(ctx, ctx.directory(p["project"]))}
    else:
        request = {"mode": "diff", **{key: _read(ctx.file(p[key]), _PY).removeprefix("\ufeff")
                                     for key in ("baseline", "candidate")}}
    args = [sys.executable, "-I", "-S", "-B", folder / "structure.py"]
    code, output = _process(folder, args, json.dumps(request, ensure_ascii=False).encode())
    if code:
        raise ValueError("AST 分析失败，请检查 Python 语法版本和文件复杂度")
    result = json.loads(output)
    if "error" in result:
        raise ValueError(result["error"])
    report = _save(ctx, result)
    if not imports:
        return {"report": report, **{key: result[key] for key in ("added", "removed", "changed")}}
    graph = ctx.out("imports.dot")
    cyclic = {module for group in result["cycles"] for module in group}
    lines = ["digraph Python {", "  rankdir=LR;"]
    for name in result["paths"]:
        color = "#b44320" if name in cyclic else "#335596"
        lines.append(f'  "{name}" [shape=box,color="{color}"];')
    lines.extend(f'  "{a}" -> "{b}";' for a, b in result["edges"])
    graph.write_text("\n".join([*lines, "}", ""]), encoding="utf8", newline="\n")
    return {"report": report, "graph": str(graph), "modules": len(result["paths"]),
            "unresolved_count": len(result["unresolved"]),
            **{key: result[key] for key in ("cycles", "stdlib", "external", "errors")}}


def run(op: str, p: dict, ctx) -> dict:
    if op not in SPECS:
        raise ValueError("未知的代码质量操作")
    folder = (ctx.root / "resources/quality").resolve()
    if op == "quality.prettier":
        return _prettier(folder, p, ctx)
    if op.startswith("quality.ruff_"):
        return _ruff(folder, op, p, ctx)
    return _structure(folder, op, p, ctx)
