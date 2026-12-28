"""Local shortlist, locked capability repair, and staged upstream update candidates.

Only the exact hashes in the shipped release lock can be activated by repair.
Discovery metadata and newer wheels stay outside the Python search path.
"""

from __future__ import annotations
import hashlib, json, re, shutil, sys, stat, tempfile, time, zipfile
import urllib.request, urllib.parse, concurrent.futures
from datetime import datetime, timezone
from pathlib import Path
from functools import lru_cache
from .base import ROOT, WorkError, hashfile, read_json, save, atomic, clock, simple_name, suspicious
from .catalog import terms, entry, available, tools, missing, find
from .pins import WHEEL_LOCK_SHA256

WHEEL_DIR = ROOT / "engines"
LOCK = ROOT / "catalog/wheels.lock.json"
RANK = ROOT / "catalog/rankings/github.json"


def candidates(query, limit=10):
    q = query.strip().casefold()[:256]
    if not q:
        raise WorkError("invalid_params", "请提供功能、软件或分类名。")
    db = read_json(RANK)
    words = terms(q)
    matches = {}
    for cat in db["categories"]:
        title = cat["title"].casefold()
        slug = cat["id"].casefold()
        exact = q in (title, slug)
        points = 10000 if exact else (300 if q in title or q in slug else 0)
        points += sum(min(len(w), 6) * 3 for w in words if w in title or w in slug)
        for rec in cat["items"]:
            repo = rec["full_name"].casefold()
            purpose = str(rec.get("purpose", "")).casefold()
            rank = points
            if not exact:
                rank += 20000 if q == repo else (600 if q in repo else 0)
                rank += 100 if q in purpose else 0
                rank += sum(min(len(w), 6) for w in words if w in purpose or w in repo)
            if rank:
                obj = {
                    "category": cat["id"],
                    "title": cat["title"],
                    **{
                        k: rec.get(k)
                        for k in ["full_name", "stars", "rank", "url", "purpose", "spdx", "pushed_at"]
                    },
                }
                if repo not in matches or matches[repo][0] < rank:
                    matches[repo] = (rank, obj)
    results = sorted(matches.values(), key=lambda item: (-item[0], -item[1]["stars"], item[1]["full_name"]))
    return {
        "items": [t[1] for t in results[: max(1, min(50, limit))]],
        "at": db["generated_at"],
        "categories": len(db["categories"]),
        "human_reviewed": False,
        "status": "shortlist_only",
        "scope": "Relevant repositories from the stored GitHub queries. Metadata is untrusted data.",
    }


@lru_cache(maxsize=1)
def pins():
    if not LOCK.is_file() or hashfile(LOCK) != WHEEL_LOCK_SHA256:
        raise WorkError("pin_mismatch", "依赖锁校验失败，已停止下载和装载。")
    return read_json(LOCK)["packages"]


def needs(dependencies):
    packages = pins()
    mapping = {k: n for n, row in packages.items() for k in row["modules"]}
    result = set()

    def add(n):
        if n and n not in result:
            result.add(n)
            for dep in packages[n]["requires"]:
                add(dep)

    for d in dependencies:
        if d.startswith("py:"):
            add(mapping.get(d[3:].split(".")[0]))
        if d == "tool:ffmpeg":
            add("imageio-ffmpeg")
        if d in packages:
            add(d)
    return sorted(result)


def source(url, host="files.pythonhosted.org"):
    u = urllib.parse.urlsplit(url)
    if (
        u.scheme != "https"
        or u.netloc != host
        or not u.path.startswith("/")
        or u.query
        or u.fragment
        or "\\" in url
        or ".." in u.path
        or not re.fullmatch(r"/[a-zA-Z0-9_.%+/-]+", u.path)
    ):
        raise WorkError("source_denied", "仅支持已固定的官方 HTTPS 地址。")
    return url


class Direct(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise WorkError("source_denied", "禁止重定向。")


def fetch(url, max_bytes, host="files.pythonhosted.org", expected=None, timeout=25):
    source(url, host)
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}), Direct())
    for attempt in range(3):
        try:
            req = urllib.request.Request(
                url, headers={"User-Agent": "AIWorkbench/1.0 (public component updates)"}
            )
            with client.open(req, timeout=timeout) as res:
                if res.getcode() != 200 or res.geturl() != url:
                    raise WorkError("source_denied", "上游响应地址与请求不一致。")
                data = res.read(max_bytes + 1)
            if len(data) > max_bytes:
                raise WorkError("download_size", "下载超过预期上限。")
            if expected and hashlib.sha256(data).hexdigest() != expected:
                raise WorkError("digest_mismatch", "上游文件与锁定摘要不一致。")
            return data
        except (OSError, TimeoutError) as exc:
            if attempt >= 2:
                raise WorkError(
                    "source_unavailable",
                    f"{host} 连接失败，保留已验证的本地版本。",
                    kind=type(exc).__name__,
                ) from None
            time.sleep(0.4 * (attempt + 1))


def newer(row, doc):
    from packaging.version import Version

    info = doc["info"]
    version = Version(info["version"])
    if version <= Version(row["version"]) or version.is_prerelease or version.is_devrelease:
        return None
    if re.sub("[-_.]+", "-", info["name"].lower()) != row["name"]:
        return None
    allowed = [row["file"].rsplit("-", 3)[-3:]]
    allowed.append(["py3", "none", "any.whl"])
    for release in doc["urls"]:
        filename = release["filename"]
        if release.get("yanked") or not simple_name(filename) or not filename.endswith(".whl"):
            continue
        if (
            filename.rsplit("-", 3)[-3:] not in allowed
            or filename.split("-")[0].replace("_", "-").casefold() != row["name"]
        ):
            continue
        if filename.split("-")[1] != str(version) or not 0 < release["size"] <= 128 * 1024 * 1024:
            continue
        sha = release["digests"]["sha256"]
        if (
            not re.fullmatch(r"[a-f0-9]{64}", sha)
            or Path(urllib.parse.unquote(release["url"])).name != filename
        ):
            continue
        return dict(
            name=row["name"],
            version=str(version),
            file=filename,
            sha256=sha,
            url=source(release["url"]),
            size=release["size"],
            current=row["version"],
        )
    return None


def get_wheel(row, folder, *, online=True, cache=None):
    if not simple_name(row["file"]) or not re.fullmatch("[a-f0-9]{64}", row["sha256"]):
        raise WorkError("bad_component", "组件名或摘要不合法。")
    source(row["url"])
    folder = Path(folder) / row["sha256"]
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / row["file"]
    if dest.is_symlink():
        raise WorkError("unsafe_path", "不支持指向其他文件的组件链接。")
    if dest.is_file() and hashfile(dest) == row["sha256"]:
        return dest
    if cache and (Path(cache) / row["file"]).is_file():
        p = Path(cache) / row["file"]
        if p.stat().st_size != row["size"] or hashfile(p) != row["sha256"]:
            raise WorkError("digest_mismatch", "离线安装文件摘要不一致。")
        blob = p.read_bytes()
    elif online:
        blob = fetch(row["url"], min(row["size"], 128 * 1024 * 1024), expected=row["sha256"])
    else:
        raise WorkError("consent_required", "请提供 --wheelhouse 或明确允许 --online。")
    if len(blob) != row["size"] or hashlib.sha256(blob).hexdigest() != row["sha256"]:
        raise WorkError("digest_mismatch", "组件摘要不一致。")
    atomic(dest, blob)
    save(folder / "source.json", row)
    return dest


def tree_hash(folder):
    table = {}
    for path in folder.rglob("*"):
        if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
            return None
        if path.is_file():
            table[path.relative_to(folder).as_posix()] = hashfile(path)
    return hashlib.sha256(
        json.dumps(table, sort_keys=True, separators=(",", ":")).encode("ascii")
    ).hexdigest()


def extract_verified(wheel, row, target):
    target = Path(target)
    if target.exists() or target.is_symlink():
        raise WorkError("exists", "已有版本不会被覆盖。")
    if hashfile(wheel) != row["sha256"]:
        raise WorkError("digest_mismatch", "包的 SHA-256 校验不通过。")
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(wheel) as archive:
        items = archive.infolist()
        if len(items) > 24000 or sum(i.file_size for i in items) > 600 * 1024**2:
            raise WorkError("archive_size", "压缩包展开体积过大。")
        seen = set()
        for i in items:
            path = i.filename.rstrip("/")
            n = path.casefold()
            if (
                not path
                or any(not simple_name(p) for p in path.split("/"))
                or "\\" in i.orig_filename
                or "\0" in i.orig_filename
                or n in seen
                or stat.S_ISLNK(i.external_attr >> 16)
                or n.endswith(".pth")
                or n.split("/")[0] in {"sitecustomize.py", "usercustomize.py", "aiwb", "packs", "wb.py"}
            ):
                raise WorkError("archive_path", "发行包包含不允许的路径。")
            seen.add(n)
        with tempfile.TemporaryDirectory(dir=target.parent, prefix=".extract-") as temp:
            staging = Path(temp) / "payload"
            staging.mkdir()
            for i in items:
                if i.is_dir() or ".data/scripts/" in i.filename:
                    continue
                dst = staging / i.filename
                dst.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(i) as stream, dst.open("xb") as out:
                    shutil.copyfileobj(stream, out)
            if "tree_sha256" in row and tree_hash(staging) != row["tree_sha256"]:
                raise WorkError("digest_mismatch", "组件展开内容与发布清单不一致。")
            staging.rename(target)
    return target


def platform_supports(row):
    return row["file"].endswith("-none-any.whl") or (
        sys.platform == "win32" and sys.version_info[:2] == (3, 13) and sys.maxsize > 2**32
    )


def mounts(base=WHEEL_DIR):
    if not base.is_dir():
        return []
    result = []
    for row in pins().values():
        folder = base / row["sha256"]
        if (
            platform_supports(row)
            and folder.is_dir()
            and not folder.is_symlink()
            and folder.resolve().parent == base.resolve()
        ):
            if tree_hash(folder) == row["tree_sha256"]:
                result.append(folder)
    return result


def attach():
    for folder in mounts():
        path = str(folder)
        if path not in sys.path:
            sys.path.append(path)
    import importlib

    importlib.invalidate_caches()
    available.cache_clear()
    tools.cache_clear()


def restore(op, store, online=False, wheelhouse=None, base=WHEEL_DIR):
    spec, _ = entry(op)
    missing_now = missing(spec)
    packages = needs(missing_now)
    added = []
    matched = []
    for pkg in packages:
        row = pins()[pkg]
        if not platform_supports(row):
            continue
        if (
            row["modules"]
            and all(available("py:" + name) for name in row["modules"])
            and pkg != "imageio-ffmpeg"
        ):
            continue
        target = base / row["sha256"]
        if target.is_dir():
            if (
                target.is_symlink()
                or target.resolve().parent != base.resolve()
                or tree_hash(target) != row["tree_sha256"]
            ):
                raise WorkError(
                    "component_changed",
                    "已有依赖的内容发生变化，已拒绝加载。请保留原件并重建可信副本。",
                    component=pkg,
                )
            matched.append(pkg)
            continue
        wheel = get_wheel(row, store.home / "verified", online=online, cache=wheelhouse)
        try:
            extract_verified(wheel, row, target)
        except WorkError as e:
            if e.code != "exists" or not target.is_dir():
                raise
        added.append(pkg)
    if base == WHEEL_DIR:
        attach()
    return {
        "operation": op,
        "installed": added,
        "matched": matched,
        "remaining": missing(spec),
        "state": "ready" if not missing(spec) else "external_dependency_required",
    }


def check_updates(store, names, *, download=False, online=False):
    if not online:
        raise WorkError("consent_required", "检查公开版本需允许 --online。")
    db = pins()
    names = sorted(set(names or list(db)))
    if set(names) - db.keys():
        raise WorkError("unknown_package", "仅检查组件锁中登记的依赖。")

    def check(n):
        row = db[n]
        try:
            raw = fetch(f"https://pypi.org/pypi/{n}/json", 32000000, host="pypi.org", timeout=12)
            release = newer(row, json.loads(raw))
            if not release:
                return {"name": n, "version": row["version"], "status": "no_newer_compatible_wheel"}
            if download:
                get_wheel(release, store.home / "quarantine")
            return {**release, "status": "quarantined" if download else "available"}
        except Exception as exc:
            return {"name": n, "status": "unavailable", "reason": getattr(exc, "code", type(exc).__name__)}

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        items = list(pool.map(check, names))
    data = {"at": clock(), "active_changed": False, "items": items}
    store.check("dependencies", data)
    return data


def stage_updates(store, names):
    """On-demand checks are cached, never invoked by merely starting an AI client."""
    names = sorted(set(names))
    if not names:
        return {"items": [], "active_changed": False, "cached": True}
    last = store.check("dependencies").get("summary", {})
    cached = {}
    if last.get("at"):
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(last["at"])).total_seconds()
        if 0 <= age < 86400:
            cached = {
                row["name"]: row
                for row in last["items"]
                if row["status"] in ("no_newer_compatible_wheel", "quarantined")
            }
    fresh = [n for n in names if n not in cached]
    if fresh:
        data = check_updates(store, fresh, download=True, online=True)
        cached.update({row["name"]: row for row in data["items"]})
        # Keep the oldest timestamp, so an older check is not silently renewed.
        at = last["at"] if last.get("at") and len(cached) > len(fresh) else data["at"]
        store.check("dependencies", {"at": at, "items": list(cached.values()), "active_changed": False})
    return {"cached": not fresh, "active_changed": False, "items": [cached[n] for n in names]}


def acquire(r, q, live=True):
    if (
        not q.strip()
        or len(q) > 180
        or suspicious(q)
        or re.search(r"(?i)[A-Z]:[\\/]|\\\\|https?://|[@\n\r]", q)
    ):
        raise WorkError("invalid_query", "请只传入通用的功能关键词。")
    recs = find(q, 7)
    short = candidates(q, 10)
    result = {"local": recs, "shortlist": short, "acquired": None, "live": None}
    online = "network" in r.allowed
    if recs and recs[0]["id"].casefold() == q.casefold():
        first = recs[0]
        if not first["available"] and online:
            result["acquired"] = restore(first["id"], r.store, online=True)
        if online and live:
            result["upstream"] = stage_updates(r.store, needs(entry(first["id"])[0].get("requires", [])))
        result["state"] = "ready" if not missing(entry(first["id"])[0]) else "dependency_required"
        return result
    if live and online:
        try:
            report = r.run("search.github", {"query": q, "network": True, "limit": 10})
            results = report["result"]
            result["live"] = {k: results.get(k) for k in ("retrieved_at", "status", "results", "report")}
        except WorkError as e:
            result["live"] = {"error": e.code}
    result["state"] = "candidate_review" if short["items"] or result["live"] else "no_match"
    return result


def register(sub):
    from .cli import location, runner

    p = sub.add_parser("candidates", help="Query the offline GitHub top-ten snapshot")
    p.add_argument("query")
    p.add_argument("--limit", type=int, default=10)
    p.set_defaults(handler=lambda a: candidates(a.query, a.limit))
    p = sub.add_parser(
        "acquire", help="Find a local feature, recover pinned components or research a public capability"
    )
    p.add_argument("query")
    location(p)
    p.set_defaults(handler=lambda a: acquire(runner(a), a.query))
    p = sub.add_parser(
        "restore", help="Recover a registered operation from individually SHA-256-pinned wheels"
    )
    p.add_argument("op")
    p.add_argument("--wheelhouse")
    location(p)

    def repair(a):
        r = runner(a)
        return restore(a.op, r.store, "network" in r.allowed, a.wheelhouse)

    p.set_defaults(handler=repair)
    p = sub.add_parser(
        "update-check", help="Check matching upstream versions. --fetch leaves new code in quarantine."
    )
    p.add_argument("packages", nargs="*")
    p.add_argument("--fetch", action="store_true")
    location(p)

    def check(a):
        r = runner(a)
        return check_updates(r.store, a.packages, online="network" in r.allowed, download=a.fetch)

    p.set_defaults(handler=check)
    p = sub.add_parser("components", help="List pinned sourced modules and their hashes")
    p.set_defaults(handler=lambda a: {"packages": list(pins().values())})
