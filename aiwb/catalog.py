"""Discovery without executing anything from the current project or download inbox."""

from __future__ import annotations
import importlib, importlib.util, os, re, sys, unicodedata
from functools import lru_cache
from pathlib import Path
from .base import ROOT, WorkError, input_schema, read_json, encode

# Intentional allowlist. A downloaded file alone cannot become a plugin.
PACKS = (
    "animation",
    "appqa",
    "blender",
    "botany",
    "cad",
    "defense",
    "desktop",
    "frontier",
    "game",
    "office",
    "post",
    "prompt",
    "search",
    "sound",
    "three",
    "video",
    "visual",
    "webqa",
    "freecad",
    "nativeqa",
    "ocr",
    "speech",
    "design",
    "quality",
    "textdata",
    "vfx",
    "music",
    "diagram",
    "gamebridge",
    "androidlab",
    "comfy",
)
SYNONYMS = {
    "design.trace": "照片转矢量图 照片变成矢量图 位图转矢量图 矢量化 描摹 vectorize bitmap",
    "video.soundtrack": "视频配乐 添加背景音乐 添加音轨 到视频 配音替换 混合音轨",
    "visual.retouch": "修图 照片修复 修补 像素编辑",
    "speech.transcribe": "自动语音转字幕 音频转字幕 提取台词 视频语音识别 转录",
    "qr.segno": "生成二维码 二维码编码 QR code",
    "qr.qrcode": "生成二维码 二维码编码 QR code",
    "webqa.static": "网页测试 离线检查链接",
    "vfx.bloom": "光效 光晕 发光 高光",
    "video.trim": "剪辑视频片段 截取 切片 裁剪 剪掉开头 视频剪切 剪视频 cut video",
    "video.join": "拼接视频 合并剪辑片段 转场 电影剪接 视频混剪 剪成短片",
    "video.export": "压缩视频 转码 导出成片 mp4",
    "video.reframe": "竖屏 横屏 裁画幅 视频比例 reframe",
    "video.grade": "电影调色 色调 色彩 调色预设",
    "visual.resize": "缩略图 图片改大小 图片缩放 裁剪图片 resize photo",
    "sound.normalize": "响度标准化 音量均衡 声音大小一致 normalize loudness",
    "sound.duck": "有说话就压低音乐 配乐闪避 人声突出",
    "sound.denoise": "音频降噪 去噪 消除杂音 降低背景噪音",
    "game.level_generate": "生成迷宫游戏关卡 做一个迷宫 生成地图",
    "game.export_web": "做小游戏 做一个游戏 游戏发布 网页游戏 html game",
    "appqa.apk": "安卓测试 手机应用安装包 手机APP 测试应用",
    "webqa.browser": "网站测试 页面测试 模拟浏览器 自动化测试 验收交互",
    "defense.binary_info": "静态逆向分析 文件格式分析 程序架构 二进制元数据",
    "cad.panel": "工业设计 外壳面板 零件制图 工程图 cnc",
    "cam.path_report": "刀路仿真 CNC离线模拟 数控",
    "flower.paint": "画朵花 制作花朵 画一朵花 水彩花 插画",
    "flower.vector": "画朵花 绘制花朵 矢量花 花朵设计",
    "flower.blender": "画朵花 建模花朵 三维花 3d花朵",
    "search.web": "实时搜索 全网搜索 查询最新 搜索引擎 网络检索",
    "search.scholar": "学术前沿 论文检索 Nature 最新研究",
    "search.github": "开源软件搜索 查找开源项目",
    "prompt.compose": "生成提示词 优化指令 提示工程",
}
EXECUTABLES = {
    "ffmpeg": ("ffmpeg", r"03 Shotcut/程序/ffmpeg.exe"),
    "ffprobe": ("ffprobe", r"03 Shotcut/程序/ffprobe.exe"),
    "melt": ("melt", r"03 Shotcut/程序/melt.exe"),
    "blender": ("blender", r"10 Blender/程序/blender.exe"),
    "inkscape": ("inkscape", r"08 Inkscape/程序/bin/inkscape.exe"),
    "natron": ("NatronRenderer", r"02 Natron/程序/bin/NatronRenderer.exe"),
    "krita": ("krita", r"07 Krita/程序/bin/krita.exe"),
    "tahoma": ("Tahoma2D", r"11 Tahoma2D/程序/Tahoma2D.exe"),
    "audacity": ("audacity", r"09 Audacity/程序/Audacity.exe"),
    "freecad": ("FreeCADCmd", r"01 FreeCAD/程序/bin/FreeCADCmd.exe"),
    "node": ("node", None),
    "browser": ("chromium", None),
    "magick": ("magick", None),
    "java": ("java", None),
    "adb": ("adb", None),
    "aapt2": ("aapt2", None),
    "emulator": ("emulator", None),
    "flutter": ("flutter", None),
    "git": ("git", None),
    "rg": ("rg", None),
}


def workbench_root():
    return next(
        (p for p in ROOT.parents if (p / ".ai_workbench_root").is_file()),
        ROOT,
    )


@lru_cache(maxsize=1)
def tools():
    # A marker locates SDKs, but only the installation layout can supply Apps.
    def ordinary(path, kind):
        info = path.lstat()
        unsafe = stat.FILE_ATTRIBUTE_REPARSE_POINT | stat.FILE_ATTRIBUTE_OFFLINE
        return kind(info.st_mode) and not (info.st_file_attributes & unsafe)

    def local_desktop_app(path):
        try:
            for parent in reversed(path.parents):
                if not ordinary(parent, stat.S_ISDIR):
                    return None
            if ordinary(path, stat.S_ISREG):
                resolved = path.resolve(strict=True)
                if resolved == path and resolved.is_relative_to(wb / "Apps" / "Desktop"):
                    return resolved
        except (OSError, RuntimeError, ValueError):
            pass
        return None

    if os.name == "nt":
        import stat

        # Check the drive and each ancestor before even looking for a marker.
        if (not ROOT.is_absolute() or not re.fullmatch(r"[A-Za-z]:", ROOT.drive)
                or ".." in ROOT.parts):
            return {}
        try:
            from ctypes import windll
            if windll.kernel32.GetDriveTypeW(ROOT.anchor) not in (2, 3, 6):
                return {}
            for part in (*reversed(ROOT.parents), ROOT):
                if not ordinary(part, stat.S_ISDIR):
                    return {}
        except (OSError, ImportError, AttributeError):
            return {}

        wb = ROOT
        installed = False
        # A shallow checkout can still use explicit tools and PATH, but not a drive-root marker.
        marker_parents = ROOT.parents[:-1] if len(ROOT.parents) > 2 else ()
        for parent in marker_parents:
            try:
                if ordinary(parent / ".ai_workbench_root", stat.S_ISREG):
                    wb = parent
                    installed = ROOT == wb / ".ai-workbench" / "capsule"
                    break
            except FileNotFoundError:
                continue
            except OSError:
                break
    else:
        wb = workbench_root()
    local = wb / "工具 Tools"
    pf = Path(os.environ.get("ProgramFiles", "C:/Program Files"))
    pf32 = Path(os.environ.get("ProgramFiles(x86)", "C:/Program Files (x86)"))
    candidates = {k: [] for k in EXECUTABLES}
    portable = {}
    if os.name == "nt":
        candidates["ffmpeg"] += sorted(
            (ROOT / "vendor/imageio_ffmpeg/binaries").glob("ffmpeg-*.exe"), reverse=True
        )
        if (ROOT / "engines").is_dir():
            from .updates import mounts

            for mount in mounts():
                candidates["ffmpeg"] += sorted(
                    (mount / "imageio_ffmpeg/binaries").glob("ffmpeg-*.exe"), reverse=True
                )
        candidates["browser"] += [
            pf / "Google/Chrome/Application/chrome.exe",
            pf32 / "Microsoft/Edge/Application/msedge.exe",
            pf / "Microsoft/Edge/Application/msedge.exe",
        ]
        candidates["magick"] += sorted(pf.glob("ImageMagick-*/magick.exe"), reverse=True)
        candidates["node"] += [ROOT / "bin/node.exe", pf / "nodejs/node.exe"]
        candidates["aapt2"] += sorted((local / "Android/sdk/build-tools").glob("*/aapt2.exe"), reverse=True)
        candidates["adb"] += [local / "Android/sdk/platform-tools/adb.exe"]
        candidates["emulator"] += [
            local / "Android/sdk/emulator/emulator.exe",
        ]
        candidates["flutter"] += [local / "Flutter/flutter/bin/flutter.bat"]
        candidates["java"] += sorted((pf / "Microsoft").glob("jdk-*/bin/java.exe"), reverse=True)
        candidates["git"] += [pf / "Git/cmd/git.exe"]
        if installed:
            for key, (_, suffix) in EXECUTABLES.items():
                if suffix:
                    portable[key] = wb / "Apps" / "Desktop" / suffix
                    candidates[key].append(portable[key])
    # Config is local to the installation, never read a config from an input project.
    overrides = ROOT / "config.local.json"
    cfg = read_json(overrides).get("tools", {}) if overrides.is_file() else {}
    found = {}
    path_dirs = []
    for folder in os.get_exec_path():
        if not folder or folder.startswith(("\\\\", "//")) or not Path(folder).is_absolute():
            continue
        try:
            if Path(folder).resolve() != Path.cwd().resolve():
                path_dirs.append(Path(folder))
        except OSError:
            continue
    for name, (exe, _) in EXECUTABLES.items():
        if name in cfg:
            v = cfg[name]
            if v is False:
                continue
            if not isinstance(v, str) or v.startswith(("\\\\", "//")) or not Path(v).is_absolute():
                raise WorkError("invalid_config", f"工具路径必须为本地绝对路径 {name}")
            candidates[name] = [Path(v)]
        else:
            # Ignore implicit current-directory lookup and relative PATH entries.
            for folder in path_dirs:
                for suffix in [".exe"] if os.name == "nt" else [""]:
                    candidates[name].append(Path(folder) / (exe + suffix))
        for path in candidates[name]:
            if path is portable.get(name):
                resolved = local_desktop_app(path)
                if resolved is not None:
                    found[name] = resolved
                    break
            elif path.is_file() and (os.name == "nt" or os.access(path, os.X_OK)):
                found[name] = path.resolve()
                break
    return found


@lru_cache(maxsize=256)
def available(dep):
    kind, _, k = dep.partition(":")
    if kind == "resource":
        base = ROOT / "resources"
        rel = Path(k)
        if not k or rel.is_absolute() or ".." in rel.parts or ":" in k or k.startswith(("\\", "/")):
            return False
        path = base / rel
        return path.resolve().is_relative_to(base) and path.is_file()
    if kind == "os":
        return k == sys.platform
    if kind == "tool":
        return k in tools()
    if kind == "py":
        try:
            return importlib.util.find_spec(k) is not None
        except (ValueError, ModuleNotFoundError, ImportError):
            return False
    if kind == "js":
        return (ROOT / "vendor_js/node_modules" / k / "package.json").is_file()
    return False


def missing(spec):
    deps = [d for d in spec.get("requires", []) if not available(d)]
    return deps


_OP_ID = re.compile(r"[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)+")
_SPEC_FIELDS = {"summary", "engine", "inputs", "required", "outputs", "tags", "example"}
_QUERY_TARGETS = {
    "检查 sha256": "defense.checksum",
    "制作图集": "game.atlas_pack",
    "相机稳定": "video.stabilize",
    "表格清洗": "table.clean",
    "生成工作流": "comfy.build",
}


def _stamp(path):
    st = path.stat()
    return st.st_ino, st.st_size, st.st_mtime_ns


@lru_cache(maxsize=1)
def _read_discovery(root, index_stamp, packs_stamp, packs):
    path = root / "catalog/operations.json"
    data = read_json(path)
    if not isinstance(data, dict) or data.get("schema") != "aiwb.op/1":
        raise WorkError("invalid_catalog", "工具索引格式错误，请检查 catalog/operations.json。")
    rows = data.get("registry")
    if not isinstance(rows, dict) or type(data.get("count")) is not int or data["count"] != len(rows):
        raise WorkError("invalid_catalog", "工具索引条目数与声明不符。")
    installed = {name for name in packs if (root / "packs" / (name + ".py")).is_file()}
    records = {}
    for op, row in rows.items():
        if (not _OP_ID.fullmatch(op) or not isinstance(row, dict) or row.get("name") != op
                or row.get("pack") not in packs or not isinstance(row.get("summary"), str)
                or not isinstance(row.get("engine"), str)):
            raise WorkError("invalid_catalog", "工具索引包含无效标识或模块。")
        for field in ("tags", "requires", "scope"):
            if not isinstance(row.get(field), list) or not all(isinstance(v, str) for v in row[field]):
                raise WorkError("invalid_catalog", "工具索引包含无效的标签、依赖或权限。")
        if set(row["scope"]) - {"network", "trusted"}:
            raise WorkError("invalid_catalog", "工具索引包含未知权限。")
        if row["pack"] in installed:
            records[op] = row
    if _stamp(path) != index_stamp or _stamp(root / "packs") != packs_stamp:
        raise WorkError("input_changed", "读取工具索引时文件发生变化。")
    return records


def discovery():
    """Read the published discovery snapshot. Actual execution uses the pack's live SPECS."""
    return _read_discovery(ROOT, _stamp(ROOT / "catalog/operations.json"), _stamp(ROOT / "packs"), PACKS)


@lru_cache(maxsize=64)
def _load_pack(root, name):
    if name not in PACKS:
        raise WorkError("invalid_catalog", "工具模块未登记。")
    path = root / "packs" / (name + ".py")
    qualified = "packs." + name
    location = importlib.util.find_spec(qualified)
    if location is None or not location.origin or Path(location.origin).resolve() != path.resolve():
        raise WorkError("invalid_catalog", "工具模块来源与安装目录不符。")
    mod = importlib.import_module(qualified)
    if not callable(getattr(mod, "run", None)) or not isinstance(getattr(mod, "SPECS", None), dict):
        raise ValueError("Invalid pack " + name)
    encode(mod.SPECS)
    for op, spec in mod.SPECS.items():
        if not _OP_ID.fullmatch(op) or not isinstance(spec, dict) or not _SPEC_FIELDS <= spec.keys():
            raise ValueError("Incomplete operation spec in " + name)
    return mod


@lru_cache(maxsize=1)
def registry():
    """Import all installed packs for explicit diagnostics and catalog generation."""
    records, failed = {}, {}
    for name in PACKS:
        if not (ROOT / "packs" / (name + ".py")).is_file():
            continue
        try:
            mod = _load_pack(ROOT, name)
            if records.keys() & mod.SPECS.keys():
                raise ValueError("Duplicate operation in " + name)
            records.update({op: (s, mod) for op, s in mod.SPECS.items()})
        except Exception as e:
            failed[name] = type(e).__name__ + ": " + str(e)[:200]
    return dict(sorted(records.items())), failed


def lookup(op):
    """Resolve one allowlisted operation. The catalog can route; it cannot grant scopes."""
    row = discovery().get(op) if isinstance(op, str) else None
    if row is None:
        return None
    try:
        module = _load_pack(ROOT, row["pack"])
    except (ImportError, OSError, ValueError) as exc:
        raise WorkError("invalid_catalog", "已登记的工具模块无法载入。", operation=op) from exc
    spec = module.SPECS.get(op)
    if (spec is None or set(row["scope"]) != set(scopes(spec))
            or row["requires"] != spec.get("requires", []) or row.get("inputSchema") != input_schema(spec)):
        raise WorkError("invalid_catalog", "工具声明与已发布索引不一致，请重新导出。", operation=op)
    return spec, module


def entry(op):
    found = lookup(op)
    if found is None:
        raise WorkError(
            "unknown_operation", f"未登记此功能 {str(op)[:100]}，可用 find 和 candidates 检索。"
        )
    return found


def describe(op):
    spec, mod = entry(op)
    deps = missing(spec)
    return {
        "id": op,
        "pack": mod.__name__.split(".")[-1],
        "available": not deps,
        "missing": deps,
        "scopes": scopes(spec),
        "spec": spec,
        "inputSchema": input_schema(spec),
    }


def scopes(s):
    return [k for k, t in (("network", "network"), ("trusted", "trusted_input")) if s.get(t)]


def _norm(text):
    return unicodedata.normalize("NFKC", text).lower().strip()


def terms(q):
    words = set(re.findall(r"[a-z0-9_]+", q))
    for s in re.findall(r"[\u3400-\u9fff]+", q):
        words.add(s)
        for size in (2, 3, 4):
            words.update(s[i : i + size] for i in range(len(s) + 1 - size))
    return words - {
        "帮我",
        "一个",
        "使用",
        "工作",
        "工作台",
        "人工",
        "智能",
        "软件",
        "帮忙",
        "ai",
        "the",
        "and",
        "make",
        "please",
    }


@lru_cache(maxsize=1)
def product_index():
    return read_json(ROOT / "catalog/products.json")


def _terms_for(product):
    return {_norm(s) for s in [product["id"], product["name"], *product.get("aliases", [])]}


def products(query, limit=12):
    q = _norm(query)[:256]
    db = product_index()
    exact = [p for p in db["products"] if q in _terms_for(p)]
    hits = []
    records = discovery()
    for p in exact or db["products"]:
        names = _terms_for(p)
        broad = bool(exact) or any(q in name for name in names) or q in _norm(db["groups"][p["group"]])
        features = [
            f
            for f in p["features"]
            if broad or q in _norm(f["task"] + " " + f["task_en"] + " " + " ".join(f["ops"]))
        ]
        if not features:
            continue
        ops = sorted({op for f in features for op in f["ops"]})
        hits.append(
            {
                "name": p["name"],
                "id": p["id"],
                "features": features,
                "ops": ops,
                "links": p["full_version"],
                "available_ops": [op for op in ops if op in records and not missing(records[op])],
            }
        )
    return {"matches": hits[:limit], "total": len(hits), "modes": db["modes"]}


def _match(op, row, deps):
    return {"id": op, "summary": row["summary"], "engine": row["engine"],
            "available": not deps, "missing": deps, "scopes": list(row["scope"])}


@lru_cache(maxsize=512)
def _search_fields(op, tags, synonyms, summary, engine):
    return op, _norm(" ".join(tags)), _norm(synonyms), _norm(summary), _norm(engine)


def find(query="", limit=12):
    q = _norm(query)[:1024]
    records = discovery()
    if limit == 1 and q in records:
        row = records[q]
        return [_match(q, row, missing(row))]
    tokens = terms(q)
    linked = {}
    if q and (ROOT / "catalog/products.json").is_file():
        for product in product_index()["products"]:
            names = _terms_for(product)
            brand = q in names
            if not brand and not any(
                (len(s) > 1 and (s in tokens or (len(s) >= 3 and s in q))) for s in names
            ):
                continue
            for row in product["features"]:
                for op in row["ops"]:
                    linked[op] = max(linked.get(op, 0), 1000 if brand else 65)
    matches = []
    for op, s in records.items():
        fields = _search_fields(op, tuple(s["tags"]), SYNONYMS.get(op, ""), s["summary"], s["engine"])
        score = 1 if not q else linked.get(op, 0)
        if _QUERY_TARGETS.get(q) == op:
            score += 1200
        if q:
            if op == q:
                score += 10000
            if op.startswith(q):
                score += 300
            if any(q in f for f in fields):
                score += 60
            for word in tokens:
                score += max(
                    [weight * min(len(word), 6) for f, weight in zip(fields, [6, 4, 5, 3, 2]) if word in f]
                    or [0]
                )
        if score:
            deps = missing(s)
            matches.append((score, _match(op, s, deps)))
    matches.sort(key=lambda t: (-t[0], not t[1]["available"], t[1]["id"]))
    return [m[1] for m in matches[:limit]]


def doctor():
    records, failed = registry()
    not_ready = {op: missing(s) for op, (s, _) in records.items() if missing(s)}
    return {
        "total": len(records),
        "ready": [k for k in records if k not in not_ready],
        "unavailable": not_ready,
        "failed_packs": failed,
        "python": sys.version.split()[0],
        "tools": {n: str(p) for n, p in tools().items()},
    }
