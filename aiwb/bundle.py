"""Data-free portable releases. Private state, grants, projects and download caches stay local."""

from __future__ import annotations
import os, hashlib, zipfile, tempfile, time
from pathlib import Path
from .base import ROOT, VERSION, MAX_JSON, WorkError, encode, load, read_json, hashfile, atomic, clock, is_protected, simple_name

PROFILES = {"core": "轻量核心", "windows": "Windows 标准版", "full": "Windows 全功能模块"}
INCLUDE = {
    "aiwb",
    "bin",
    "catalog",
    "connections",
    "docs",
    "evidence",
    "examples",
    "licenses",
    "packs",
    "resources",
    "runtime",
    "scripts",
    "tests",
    "vendor",
    "vendor_js",
    "portable_lib",
    "recipes",
    "policies",
}
TOP = {
    "wb.py",
    "wb.cmd",
    "START.md",
    "README.md",
    "AGENTS.md",
    "CONTRACT.md",
    "AI工作台.cmd",
    "运行说明.txt",
}
IGNORE = {
    "__pycache__",
    "_cache",
    ".pytest_cache",
    ".git",
    ".ruff_cache",
    ".mypy_cache",
    ".cache",
    ".fetch",
    "AIWB-output",
    ".bin",
    ".local-temp",
    "_scratch",
    "_tmp",
    "__MACOSX",
    "node_modules_cache",
}
LIGHT_PY = {
    "colorama",
    "defusedxml",
    "et_xmlfile",
    "pypdf",
    "pysubs2",
    "pyparsing",
    "typing_extensions",
    "packaging",
    "segno",
    "qrcode",
    "png",
    "barcode",
    "markdown_it",
    "mdurl",
    "mido",
    "webcolors",
    "webencodings",
    "tinycss2",
    "bs4",
    "soupsieve",
    "click",
    "openpyxl",
    "xlrd",
    "xlsxwriter",
    "yaml",
}
LIGHT_DISTS = LIGHT_PY | {"beautifulsoup4", "python_barcode", "pypng", "markdown_it_py", "pyyaml"}
WIN_PY = {
    "pillow",
    "pil",
    "numpy",
    "numpy.libs",
    "lxml",
    "python_docx",
    "docx",
    "pptx",
    "python_pptx",
    "rapidfuzz",
    "rapidfuzz.libs",
    "zxingcpp",
    "zxing_cpp",
    "zxing_cpp.libs",
    "fonttools",
    "ezdxf",
    "_yaml",
}
PROTECTED_SUFFIXES = {
    ".tmp",
    ".pyc",
    ".pyo",
    ".log",
    ".part",
    ".bak",
    ".whl",
    ".sqlite",
    ".db",
    ".sqlite3",
    ".pfx",
    ".p12",
    ".key",
    ".pem",
}


def destination(rel, profile):
    if profile not in PROFILES or rel.is_absolute() or ".." in rel.parts or not rel.parts:
        return None
    n = rel.as_posix()
    head = rel.parts[0]
    if n == "examples/defense/events.log" and profile == "full":
        return n
    if (
        (head not in INCLUDE and n not in TOP)
        or set(rel.parts) & IGNORE
        or is_protected(rel)
        or rel.suffix.casefold() in PROTECTED_SUFFIXES
    ):
        return None
    if n.startswith(
        ("examples/vfx/review/", "vendor/bin/", "vendor/share/", "vendor/docs/", "vendor_js/node_modules/.")
    ):
        return None
    if head == "resources" and rel.name.startswith("."):
        return None
    if head == "vendor_js":
        if profile != "full":
            return None
        if n.startswith("vendor_js/node_modules/three/"):
            item = n.split("three/", 1)[1]
            if item not in {
                "build/three.core.js",
                "build/three.module.js",
                "package.json",
                "LICENSE",
                "README.md",
            }:
                return None
    if profile == "core" and (
        head == "runtime"
        or rel.suffix.casefold() in {".exe", ".dll", ".pyd", ".wasm", ".bin", ".so", ".dylib"}
    ):
        return None
    if head == "vendor" and len(rel.parts) > 1:
        name = rel.parts[1].lower()
        if any(
            k in {"tests", "testing", "test", "benchmarks", "doc", "docs"} for k in rel.parts[2:]
        ) and name not in {"numpy", "ezdxf"}:
            return None
        if profile != "full":
            dist = (
                name.split("-", 1)[0]
                if name.endswith(".dist-info")
                else (name[:-3] if name.endswith(".py") else name)
            )
            if profile == "windows" and dist.split(".cp")[0].removesuffix(".pyd") in WIN_PY:
                return n
            if dist not in LIGHT_DISTS or name == "yaml" and profile == "core":
                return None
            if profile == "core":
                return "portable_lib/" + "/".join(rel.parts[1:])
    if profile != "full":
        if head in {"tests", "evidence", "bin"}:
            return None
        if head == "scripts" and rel.name not in {"rank_github.py", "products.py", "export_catalog.py"}:
            return None
        if head == "resources" and rel.parts[1] in {"speech", "quality", "design", "ocr"}:
            if (
                rel.suffix.lower() not in {".md", ".txt", ".py", ".ps1", ".cjs", ".json"}
                or "node_modules" in rel.parts
                or "win-x64" in rel.parts
            ):
                return None
        if head == "examples" and n not in {
            "examples/recipes/film.json",
            "examples/recipes/film.values.json",
            "examples/game/level.json",
            "examples/game/generate.json",
            "examples/textdata/qr.json",
            "examples/prompt/compose-image.json",
            "examples/recipes/checksum.json",
            "examples/recipes/checksum.values.json",
            "examples/cad/panel.json",
            "examples/botany/flower.json",
        }:
            return None
    return n


def selected(profile, root=ROOT):
    files = {}
    for current, folders, names in os.walk(root, followlinks=False):
        current = Path(current)
        folders[:] = [
            name
            for name in folders
            if name not in IGNORE
            and (current != root or name in INCLUDE)
            and not (current / name).is_symlink()
            and not getattr(current / name, "is_junction", lambda: False)()
        ]
        for filename in names:
            path = current / filename
            rel = path.relative_to(root)
            name = destination(rel, profile)
            if name and not path.is_symlink():
                files[path] = name
    if len(set(s.casefold() for s in files.values())) != len(files):
        raise WorkError("bundle_duplicate", "文件名在目标系统上重复。")
    return dict(sorted(files.items(), key=lambda pair: pair[1]))


def inventory(files, profile):
    return {
        "product": "AI工作台",
        "version": VERSION,
        "profile": profile,
        "created_at": clock(),
        "files": {name: {"bytes": p.stat().st_size, "sha256": hashfile(p)} for p, name in files.items()},
    }


def verify(root=ROOT):
    manifest = root / "release.json"
    if not manifest.is_file():
        raise WorkError("missing_manifest", "未找到此版本的 release.json。")
    return _verify_files(root, read_json(manifest))


def _verify_files(root, db, *, check_parents=False):
    root = root.resolve()
    parents = {root: True}

    def safe_parent(path):
        if path not in parents:
            parents[path] = (safe_parent(path.parent) and not path.is_symlink()
                             and not getattr(path, "is_junction", lambda: False)())
        return parents[path]

    changed = []
    missing = []
    for name, row in db["files"].items():
        rel = Path(name)
        if (
            rel.is_absolute()
            or ".." in rel.parts
            or ":" in name
            or not name
            or name.startswith(("\\", "/"))
        ):
            raise WorkError("bad_manifest", "清单包含非法路径。")
        path = root / rel
        if ((check_parents and not safe_parent(path.parent))
                or path.is_symlink() or not path.resolve().is_relative_to(root)):
            changed.append(name)
        elif not path.is_file():
            missing.append(name)
        elif path.stat().st_size != row["bytes"] or hashfile(path) != row["sha256"]:
            changed.append(name)
    extras = []
    if db.get("profile") in PROFILES:
        extras = sorted(set(selected(db["profile"], root).values()) - set(db["files"]))
    return {
        "verified": not (missing or changed or extras),
        "profile": db.get("profile"),
        "files": len(db["files"]),
        "changed": changed,
        "missing": missing,
        "unexpected": extras,
    }


def _manifest_bytes(root, name):
    path = root / name
    if path.is_symlink() or path.resolve().parent != root:
        raise WorkError("bad_manifest", f"清单位置异常：{name}")
    if not path.is_file():
        raise WorkError("missing_manifest", f"缺少清单 {name}。")
    with path.open("rb") as stream:
        raw = stream.read(MAX_JSON + 1)
    if len(raw) > MAX_JSON:
        raise WorkError("bad_manifest", f"清单尺寸超限：{name}")
    return raw


def verify_active(root=ROOT, expected_sha256=None):
    """Verify a local overlay against its exact historical inventory; never used for elevation."""
    root = Path(root).resolve()
    active_bytes = _manifest_bytes(root, "release.active.json")
    digest = hashlib.sha256(active_bytes).hexdigest()
    if expected_sha256 is not None and (
        not isinstance(expected_sha256, str) or expected_sha256.lower() != digest
    ):
        raise WorkError("integrity", "当前清单与提供的 SHA-256 不符。")
    active = load(active_bytes)
    if (not isinstance(active, dict) or active.get("schema") != "aiwb.active/1"
            or set(active) != {"schema", "base_sha256", "version", "files"}):
        raise WorkError("bad_manifest", "当前清单的格式无法识别。")
    baseline = _manifest_bytes(root, "release.json")
    parent_digest = hashlib.sha256(baseline).hexdigest()
    if active.get("base_sha256") != parent_digest:
        raise WorkError("integrity", "当前清单与历史清单的 SHA-256 不符。")
    base = load(baseline)
    version = active.get("version")
    if (not isinstance(base, dict) or base.get("profile") not in PROFILES
            or not isinstance(base.get("files"), dict) or not base["files"]
            or not isinstance(version, str) or not version.strip() or len(version) > 120
            or version == base.get("version") or not isinstance(active.get("files"), dict)):
        raise WorkError("bad_manifest", "历史清单、当前版本标识或文件记录不完整。")
    files = {**base["files"], **active["files"]}
    folded = set()
    for name, row in files.items():
        parts = name.split("/")
        if (any(not simple_name(p) for p in parts) or name.casefold() in folded
                or (len(parts) == 1 and name not in TOP)
                or destination(Path(name), base["profile"]) != name
                or not isinstance(row, dict) or type(row.get("bytes")) is not int
                or row["bytes"] < 0 or not isinstance(row.get("sha256"), str)
                or len(row["sha256"]) != 64 or any(c not in "0123456789abcdef" for c in row["sha256"])):
            raise WorkError("bad_manifest", "当前文件记录包含不合法的路径、长度或摘要。")
        folded.add(name.casefold())
    result = _verify_files(root, {"profile": base["profile"], "files": files}, check_parents=True)
    return dict(result, manifest="release.active.json", version=version,
                base_sha256=parent_digest, manifest_sha256=digest)


def _active_cli(a):
    try:
        result = verify_active(expected_sha256=a.active_sha256)
        if result["verified"]:
            return result
        error = WorkError("integrity", "文件与当前清单不一致。", **result)
    except WorkError as exc:
        error = exc
    except OSError as exc:
        error = WorkError("verify_io", "读取当前安装失败。", kind=type(exc).__name__,
                          errno=exc.errno, detail=str(exc))
    # Integrity failures must remain reportable even when the application store is unavailable.
    print(encode(error.data(), getattr(a, "pretty", False)))
    raise SystemExit(2)


def build(profile, folder, root=ROOT):
    if profile not in PROFILES:
        raise WorkError("invalid_profile", "包类型无效。")
    if profile in {"windows", "full"} and not (root / "runtime/python.exe").exists():
        raise WorkError("missing_runtime", "请从完整安装位置创建 Windows 便携包。")
    if profile == "full" and not (root / "vendor/imageio_ffmpeg").is_dir():
        raise WorkError("missing_runtime", "全功能包需要本机完整模块集。")
    folder = Path(folder).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    base = "AI工作台-" + profile + "-" + VERSION
    output = folder / (base + ".zip")
    if output.exists():
        base += "-" + str(time.time_ns())
        output = folder / (base + ".zip")
    files = selected(profile, root)
    index = inventory(files, profile)
    with tempfile.TemporaryDirectory(dir=folder, prefix=".build-") as tmp:
        partial = Path(tmp) / "release.zip"
        with zipfile.ZipFile(partial, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:
            for path, name in files.items():
                z.write(path, "AI工作台/" + name)
            z.writestr("AI工作台/release.json", encode(index, True) + "\n")
        with zipfile.ZipFile(partial) as z:
            for name, record in index["files"].items():
                with z.open("AI工作台/" + name) as stream:
                    if hashlib.file_digest(stream, "sha256").hexdigest() != record["sha256"]:
                        raise WorkError("archive_corrupted", "压缩内容与清单不符。")
        if output.exists():
            raise WorkError("exists", "目标文件已存在。")
        partial.rename(output)
    sha = hashfile(output)
    atomic(output.with_suffix(".zip.sha256"), sha + "  " + output.name + "\n")
    return {
        "profile": profile,
        "file": str(output),
        "files": len(files) + 1,
        "size": output.stat().st_size,
        "installed_bytes": sum(r["bytes"] for r in index["files"].values()),
        "sha256": sha,
    }


def register(sub):
    p = sub.add_parser(
        "bundle", help="Build a transferable package without project data, grants, or personal history"
    )
    p.add_argument("profile", choices=PROFILES)
    p.add_argument("--dest", default="./AIWB-bundles")
    p.set_defaults(handler=lambda a: build(a.profile, a.dest))
    p = sub.add_parser("verify", help="Check current release files against the shipped SHA-256 manifest")
    p.add_argument("--active", action="store_true", help="Check the local overlay bound to release.json")
    p.add_argument("--active-sha256", help="Check the local overlay and require this independent digest")

    def run(a):
        if a.active or a.active_sha256 is not None:
            return _active_cli(a)
        result = verify()
        if not result["verified"]:
            raise WorkError("integrity", "模块文件与发布清单不一致。", **result)
        return result

    p.set_defaults(handler=run)
