"""Same-input comparisons. No engine wins a creative task until a human chooses."""

from __future__ import annotations
import base64, concurrent.futures, hashlib, html, io, os, re, secrets, subprocess, sys
from pathlib import Path
from .base import (
    ROOT,
    WorkError,
    encode,
    load,
    digest,
    hashfile,
    read_json,
    save,
    atomic,
    clock,
    validate,
    input_schema,
    suspicious,
    local_path,
)
from .catalog import entry, missing, scopes
from .engine import Context, effective, ensure_scope
from .state import Store

FAMILIES = {
    "qr": {
        "members": ["qr.segno", "qr.qrcode"],
        "key": "image",
        "brief": "相同内容、纠错等级与边距的二维码，先检验可读性，再比较视觉效果。",
    },
    "flower": {
        "members": ["flower.paint", "flower.vector", "flower.blender"],
        "key": "image",
        "brief": "一朵粉珊瑚色的波斯菊，金黄色花心、橄榄绿色茎叶，暖象牙色背景。",
    },
    "resize": {
        "members": ["visual.resize", "visual.resize_magick"],
        "key": "image",
        "brief": "按相同尺寸和裁切方式缩放。请对照边缘、细节、色彩与透明区域。",
    },
}


def families():
    table = dict(FAMILIES)
    ext = ROOT / "catalog/families.json"
    if ext.is_file():
        for key, info in read_json(ext).items():
            if not re.fullmatch(r"[a-z][a-z0-9_]{0,47}", key):
                raise WorkError("invalid_family", "比较组名称无效。")
            table[key] = info
    return table


def group(name):
    if name not in families():
        raise WorkError("invalid_family", "可用比较组 " + ", ".join(families()))
    return families()[name]


def fingerprint(op):
    from .catalog import tools
    import importlib.metadata as metadata

    spec, mod = entry(op)
    resources = ROOT / "resources" / mod.__name__.split(".")[-1]
    details = [op, hashfile(mod.__file__)]
    if resources.is_dir():
        for p in sorted(resources.rglob("*")):
            if (
                p.is_file()
                and p.suffix.lower() in (".py", ".js", ".cjs", ".json", ".wasm", ".pyd")
                and not {".fetch", "node_modules"} & set(p.parts)
            ):
                details.append([p.relative_to(resources).as_posix(), hashfile(p)])
    for requirement in spec.get("requires", []):
        kind, _, dep = requirement.partition(":")
        if kind == "tool":
            path = tools().get(dep)
            details.append([dep, hashfile(path) if path and path.is_file() else None])
        elif kind == "py":
            try:
                details.append(
                    [dep, metadata.version({"PIL": "pillow", "zxingcpp": "zxing-cpp"}.get(dep, dep))]
                )
            except metadata.PackageNotFoundError:
                details.append([dep, None])
    return digest(details)


def preferred(store, name):
    f = group(name)
    choices = store.choices(name, 1)
    selected = choices[0]["winners"] if choices else []
    choices_left = [op for op in selected if op in f["members"]]
    for op in choices_left + [x for x in f["members"] if x not in choices_left]:
        try:
            spec, _ = entry(op)
        except WorkError:
            continue
        if not missing(spec):
            if op in choices_left:
                tested = choices[0]["scores"].get("fingerprints", {}).get(op)
                return op, ("human" if tested == fingerprint(op) else "needs_recheck")
            return op, ("fallback" if selected else "provisional")
    raise WorkError("missing_dependency", "此组没有就绪的候选。")


def _suitable_output(report, name):
    if report.get("quality_status") == "fail":
        return False
    result = report.get("result", {})
    if name == "qr" and result.get("verified") is not True:
        return False
    path = result.get("image")
    if not isinstance(path, str):
        return False
    try:
        from PIL import Image

        f = Path(path).resolve(strict=True)
        if not f.is_relative_to(Path(report["output"]).resolve()):
            return False
        with Image.open(f) as im:
            if im.format != "PNG" or im.width * im.height > 24000000:
                return False
            im.verify()
        return True
    except (OSError, ValueError, ImportError, RuntimeError, SyntaxError):
        return False


def _annotate(r, report, primary, name, mode, earlier=None, first_cost=None):
    from . import learning

    record = learning.repaired(r.store, report["run_id"], 1, report["op"], mode, r.origin)
    report["improvements"].append(record)
    report["improvement_count"] = len(report["improvements"])
    report.update(family=name, selection=mode, original_op=primary)
    if earlier:
        report["previous_run_id"] = earlier
    receipt = Path(report["receipt"])
    data = read_json(receipt)
    if first_cost:
        totals = report["resources"]
        for k in ("steps", "tools", "module_calls", "reused", "elapsed_ms"):
            totals[k] = round(totals.get(k, 0) + first_cost.get(k, 0), 2)
        totals["attempts"] = 2
        data["resources"] = totals
    data["steps"][0]["improvements"] = report["improvements"]
    data["route"] = {k: report[k] for k in ("selection", "original_op", "previous_run_id") if k in report}
    save(receipt, data)
    return report


def resolve_route(r, name):
    """Pure lookup shared by previews and execution. Never promote a human-judged fallback on timing alone."""
    from datetime import datetime, timezone

    from .planning import family_choice

    route = family_choice(r, name)
    op, reason = route["op"], route["source"]
    if reason == "fallback":
        return {"decision": {"op": None, "source": "blocked", "basis": "approved_unavailable"}}
    if not r.adaptive or name not in ("flower", "qr", "resize") or reason in ("needs_recheck", "fallback"):
        return {"decision": route}
    records = r.store.choices(name, 1)
    approved = records[0]["winners"] if records else (FAMILIES[name]["members"] if name == "qr" else [op])
    candidates = []
    for alt in approved:
        if alt == op or alt not in FAMILIES[name]["members"]:
            continue
        spec, _ = entry(alt)
        if missing(spec) or scopes(spec):
            continue
        if records and records[0]["scores"].get("fingerprints", {}).get(alt) != fingerprint(alt):
            continue
        candidates.append(alt)
    if not candidates:
        return {"decision": route}
    key = "local_route:" + name + ":" + r.store.scope_id(r.workspace)
    previous = r.store.check(key)
    saved = previous.get("summary", {})
    version = records[0]["id"] if records else 0
    since = (
        (datetime.now(timezone.utc) - datetime.fromisoformat(previous["at"])).total_seconds()
        if previous
        else 86400
    )
    # An explicit vote, new build, new workspace or a day without a new failure resets the route.
    fresh = (
        saved.get("choice") == version
        and saved.get("primary") == op
        and saved.get("backup") in candidates
        and 0 <= since < 86400
        and saved.get("first") == fingerprint(op)
        and saved.get("second") == fingerprint(saved["backup"])
    )
    reordered = fresh and saved.get("count", 0) >= 2
    first, backup = (saved["backup"], op) if reordered else (op, candidates[0])
    live = {"op": first, "source": "engine_reordered", "basis": "verified_recovery"} if reordered else route
    return {
        "decision": live,
        "backup": backup,
        "primary": op,
        "reason": reason,
        "key": key,
        "previous": previous,
        "saved": saved,
        "version": version,
        "fresh": fresh,
        "reordered": reordered,
    }


def run_best(r, name, p):
    """Only retry a failed local tool, never a declined permission or a distinct, unapproved creative product."""
    meta = resolve_route(r, name)
    route = meta["decision"]
    first = route["op"]
    if first is None:
        raise WorkError("missing_dependency", "人工确认的方案不可用，请恢复依赖或重新比较。")
    if "backup" not in meta:
        return {
            **r.run(first, p),
            "family": name,
            "selection": route["source"],
            "choice_basis": route["basis"],
        }
    op, reason, key, previous, saved, version, fresh, reordered, backup = (
        meta[k]
        for k in (
            "primary",
            "reason",
            "key",
            "previous",
            "saved",
            "version",
            "fresh",
            "reordered",
            "backup",
        )
    )
    prior_run = None
    first_cost = None
    try:
        result = r.run(first, p)
    except WorkError as exc:
        code = exc.context.get("diagnosis", {}).get("code")
        if exc.context.get("phase") != "execution" or code not in (
            "tool_failed",
            "tool_start",
            "missing_tool",
            "invalid_result",
        ):
            raise
        prior_run = exc.context.get("run_id")
        first_cost = exc.context.get("resources")
    else:
        if _suitable_output(result, name):
            if reordered:
                return _annotate(r, result, op, name, "engine_reordered")
            if previous:
                r.store.check(key, {})
            return {**result, "family": name, "selection": reason, "choice_basis": route["basis"]}
        if result.get("quality_status") != "fail":
            return {**result, "family": name, "selection": reason if first == op else "needs_recheck"}
        prior_run = result["run_id"]
        first_cost = result.get("resources")
    out = r.run(backup, p)
    if not _suitable_output(out, name):
        raise WorkError("invalid_result", "备选实现也未通过成品检查。", previous_run_id=prior_run)
    if reordered:
        r.store.check(key, {})
    else:
        count = (saved.get("count", 0) if fresh and saved.get("backup") == backup else 0) + 1
        r.store.check(
            key,
            {
                "primary": op,
                "backup": backup,
                "first": fingerprint(op),
                "second": fingerprint(backup),
                "count": count,
                "choice": version,
                "failed_run": prior_run,
                "verified_run": out["run_id"],
            },
        )
    return _annotate(r, out, first, name, "engine_fallback", prior_run, first_cost)


def _signature(p, spec, ctx):
    files = {}

    def check(x, sc):
        if sc.get("format") == "file":
            path = ctx.file(x)
            files[digest(x)] = hashfile(path)
        if sc.get("format") == "directory":
            raise WorkError("invalid_family", "同条件评测需要冻结的文件或参数，不接受整个目录。")
        if isinstance(x, list):
            for v in x:
                check(v, sc.get("items", {}))
        if isinstance(x, dict):
            for k, v in x.items():
                check(v, sc.get("properties", {}).get(k, {}))

    check(p, input_schema(spec))
    return digest([p, files])


def _candidate(op, p, ws, out, home, ttl):
    env = dict(
        os.environ, AIWB_HOME=str(home), OMP_NUM_THREADS="2", OPENBLAS_NUM_THREADS="2", MKL_NUM_THREADS="2"
    )
    args = [
        sys.executable,
        "-I",
        "-B",
        str(ROOT / "wb.py"),
        "run",
        op,
        "--stdin",
        "--workspace",
        str(ws),
        "--out-root",
        str(out),
    ]
    try:
        r = subprocess.run(
            args,
            input=encode(p).encode(),
            env=env,
            cwd=ROOT,
            capture_output=True,
            timeout=ttl,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired:
        raise WorkError("comparison_timeout", "某个候选超时，未更改偏好。", operation=op) from None
    value = load(r.stdout)
    if r.returncode or not value.get("ok"):
        raise WorkError(
            "candidate_failed", "候选生成失败，尚未评选。", operation=op, detail=value.get("error", {})
        )
    return value


def _clean(path, kind):
    if not path.is_file() or path.stat().st_size > 32 * 1024 * 1024:
        raise WorkError("invalid_artifact", "单个预览文件必须不超过 32 MiB。")
    if kind == "image":
        from PIL import Image

        with Image.open(path) as img:
            if img.width * img.height > 24000000:
                raise WorkError("invalid_artifact", "评审图过大。")
            clean = img.convert("RGBA" if "A" in img.getbands() else "RGB")
            clean.info.clear()
            buf = io.BytesIO()
            clean.save(buf, "PNG", compress_level=5)
            return buf.getvalue(), "image/png", list(img.size)
    media = {
        "audio": {".wav": "audio/wav", ".mp3": "audio/mpeg", ".ogg": "audio/ogg"},
        "video": {".webm": "video/webm", ".mp4": "video/mp4"},
    }
    mt = media.get(kind, {}).get(path.suffix.lower())
    if not mt:
        raise WorkError("invalid_artifact", "不支持该评审文件类型。")
    return path.read_bytes(), mt, None


def _page(rid, brief, items):
    cards = []
    for letter, (blob, mime, _) in items.items():
        src = "data:" + mime + ";base64," + base64.b64encode(blob).decode("ascii")
        kind = mime.split("/")[0]
        media = (
            f'<img alt="作品 {letter}" src="{src}">'
            if kind == "image"
            else f'<{kind} controls src="{src}"></{kind}>'
        )
        cards.append(
            f'<article>{media}<label><strong>{letter}</strong><input type="checkbox" value="{letter}"><span>选这件</span></label></article>'
        )
    template = (ROOT / "resources/review/page.html").read_text("utf-8")
    return (
        template.replace("@@ID@@", rid)
        .replace("@@COUNT@@", str(len(cards)))
        .replace("@@CARDS@@", "".join(cards))
        .replace("@@BRIEF@@", html.escape(brief))
    )


def compare(r, family, p, ops=None, brief="", timeout=360):
    cfg = group(family)
    ids = ops or list(cfg["members"])
    if not 2 <= len(ids) <= 10 or len(set(ids)) != len(ids) or not set(ids) <= set(cfg["members"]):
        raise WorkError("invalid_choice", "请从同一组中选 2 至 10 个不同的候选。")
    if not 5 <= timeout <= 1800:
        raise WorkError("invalid_params", "评测时限为 5 至 1800 秒。")
    brief = brief or cfg["brief"]
    if len(brief) > 1500 or suspicious(brief):
        raise WorkError("invalid_brief", "评审文本需简短，不应包含敏感数据。")
    ctx = Context(r.workspace, r.out_root)
    params = {}
    signatures = {}
    builds = {}
    fingerprints = {}
    for op in ids:
        spec, mod = entry(op)
        if scopes(spec) or cfg["key"] not in spec["outputs"]:
            raise WorkError("invalid_family", "自动评测仅接受离线、无需项目执行权限的同类候选。")
        ensure_scope(spec, set())
        from .learning import numeric_fix
        from .planning import prerequisite

        v = effective(spec, numeric_fix(op, p)[0] if r.adaptive else p)
        validate(v, input_schema(spec), ctx=ctx)
        prerequisite(op, v)
        params[op] = v
        signatures[op] = _signature(v, spec, ctx)
        builds[op] = hashfile(mod.__file__)
        fingerprints[op] = fingerprint(op)
    if len(set(signatures.values())) != 1:
        raise WorkError("unequal_input", "各个候选的有效参数或输入文件不一致。")
    rid = secrets.token_hex(8)
    review_dir = r.out_root / ("review-" + rid)
    runs = review_dir / "runs"
    runs.mkdir(parents=True, exist_ok=False)
    from .planning import forecast

    projection = forecast(
        r,
        [{"id": "option" + str(i), "op": op, "params": params[op]} for i, op in enumerate(ids)],
        single=True,
        parallel=True,
        allow_reuse=False,
    )
    save(review_dir / "quality-plan.json", projection)
    ids = list(ids)
    secrets.SystemRandom().shuffle(ids)
    old = r.store.choices(family, 1)
    previous = old[0]["id"] if old else 0
    stamp = clock()
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(ids)) as pool:
        tasks = {
            op: pool.submit(_candidate, op, params[op], r.workspace, runs, r.store.home, timeout)
            for op in ids
        }
        results = {op: t.result() for op, t in tasks.items()}
    mapping = {}
    cards = {}
    for i, (op, result) in enumerate(results.items()):
        spec, mod = entry(op)
        if _signature(params[op], spec, ctx) != signatures[op] or fingerprints[op] != fingerprint(op):
            raise WorkError("input_changed", "评测期间输入或模块发生改变，结果不可用于设置默认项。")
        artifact = local_path(result["result"][cfg["key"]], [runs.resolve()])
        letter = chr(65 + i)
        blob, mime, dims = _clean(artifact, cfg.get("kind", "image"))
        cards[letter] = (blob, mime, dims)
        mapping[letter] = {
            "op": op,
            "sha256": hashlib.sha256(blob).hexdigest(),
            "module_sha256": builds[op],
            "fingerprint": fingerprints[op],
            "ms": result["ms"],
            "run_id": result["run_id"],
            "dimensions": dims,
        }
    if len({str(v[2]) for v in cards.values()}) != 1:
        raise WorkError("unequal_output", "候选的输出尺寸不一致，未提交盲评。")
    page = review_dir / "review.html"
    atomic(page, _page(rid, brief, cards))
    visible = review_dir / "previews"
    visible.mkdir()
    for key, (data, mt, _) in cards.items():
        atomic(visible / (key + "." + mt.split("/")[1]), data)
    record = {
        "id": rid,
        "family": family,
        "at": stamp,
        "brief_sha256": digest(brief),
        "input_sha256": signatures[ids[0]],
        "deadline_s": timeout,
        "previous": previous,
        "mode": "parallel_processes",
        "mapping": mapping,
        "review_sha256": hashfile(page),
        "review": str(page.resolve()),
    }
    save(r.store.home / "reviews" / f"{rid}.json", record)
    return {
        "review_id": rid,
        "plan_file": str(review_dir / "quality-plan.json"),
        "review": str(page),
        "labels": list(cards),
        "status": "awaiting_human",
        "preview_directory": str(visible),
        "family": family,
        "identical_parameters": True,
    }


def select(store, rid, letters, human, relocated=None):
    if not human:
        raise WorkError("human_required", "需要真实的人工反馈，收到人的选择后方可使用 --human。")
    if not re.fullmatch("[a-f0-9]{16}", rid):
        raise WorkError("invalid_review", "评选编号无效。")
    path = store.home / "reviews" / f"{rid}.json"
    if not path.is_file():
        raise WorkError("invalid_review", "当前数据库没有这轮评测的记录。")
    data = read_json(path)
    page = Path(relocated or data["review"])
    if str(page).startswith(("\\\\", "//")):
        raise WorkError("invalid_review", "必须使用本地评审页。")
    if not page.is_file() or hashfile(page) != data["review_sha256"]:
        raise WorkError("review_changed", "评审页有变化，请重新发起评测。")
    mapping = data["mapping"]
    for label, item in mapping.items():
        if not re.fullmatch("[A-J]", label):
            raise WorkError("review_changed", "预览标签无效。")
        previews = list((page.parent / "previews").glob(label + ".*"))
        if (
            len(previews) != 1
            or not previews[0].is_file()
            or previews[0].is_symlink()
            or hashfile(previews[0]) != item["sha256"]
        ):
            raise WorkError("review_changed", "评审预览文件已变化。")
    labels = list(mapping) if letters == ["all"] else [s.upper() for s in letters]
    if not 1 <= len(labels) <= 10 or not set(labels) <= mapping.keys() or len(set(labels)) != len(labels):
        raise WorkError("invalid_choice", "请选择盲评页面上的不同字母，最多十个。")
    family = data["family"]
    cfg = group(family)
    winners = []
    for letter in labels:
        item = mapping[letter]
        op = item["op"]
        if (
            op not in cfg["members"]
            or hashfile(entry(op)[1].__file__) != item["module_sha256"]
            or (item.get("fingerprint") and fingerprint(op) != item["fingerprint"])
        ):
            raise WorkError("review_changed", "入选模块已改变，请重新对比。")
        winners.append(op)
    scores = {
        "fingerprints": {
            v["op"]: v.get("fingerprint") or fingerprint(v["op"])
            for v in mapping.values()
            if v["op"] in winners
        }
    }
    result = store.choose(family, winners, rid, "human", scores, expected=data["previous"])
    return {"choice": result, "reveal": mapping}


def rollback(store, name):
    cfg = group(name)
    prev = store.choices(name, 100000)
    if not prev:
        raise WorkError("no_previous", "该组还没有可回退的更早评选。")
    rows = {r["id"]: r for r in prev}
    active = prev[0]
    if active["reason"] == "rollback":
        active = rows[int(active["evidence"])]
    target = rows.get(active["previous"])
    if target and target["reason"] == "rollback":
        target = rows[int(target["evidence"])]
    if not target:
        raise WorkError("no_previous", "已经是此组最早的选择。")
    if not set(target["winners"]) <= set(cfg["members"]):
        raise WorkError("missing_candidate", "以前的模块不在当前组中。")
    return {
        "choice": store.choose(
            name, target["winners"], str(target["id"]), "rollback", target["scores"], expected=prev[0]["id"]
        )
    }


def register(sub):
    from .cli import payload, location, runner, params

    p = sub.add_parser("compare", help="Render identical inputs for anonymous human review")
    p.add_argument("family")
    p.add_argument("--ops", nargs="+")
    p.add_argument("--brief", default="")
    p.add_argument("--timeout", type=int, default=360)
    payload(p)
    location(p)
    p.set_defaults(handler=lambda a: compare(runner(a), a.family, params(a), a.ops, a.brief, a.timeout))
    p = sub.add_parser("choose", help="Record an actual human selection, including ties")
    p.add_argument("review_id")
    p.add_argument("letters", nargs="+")
    p.add_argument("--human", action="store_true")
    p.add_argument("--relocated", help="Local review.html after moving the album")
    p.set_defaults(handler=lambda a: select(Store(), a.review_id, a.letters, a.human, a.relocated))
    p = sub.add_parser("choices", help="Review previous decisions and benchmarks")
    p.add_argument("family", nargs="?", default="")
    p.set_defaults(handler=lambda a: {"families": families(), "history": Store().choices(a.family)})
    p = sub.add_parser("rollback", help="Recover the previous selection")
    p.add_argument("family")
    p.set_defaults(handler=lambda a: rollback(Store(), a.family))
    p = sub.add_parser("best", help="Use the selected engine or an explicitly provisional fallback")
    p.add_argument("family")
    payload(p)
    location(p)
    p.set_defaults(handler=lambda a: run_best(runner(a), a.family, params(a)))
