"""Local diagnostics. Timings use events. Only fixed, non-executable signals enter automatic hints."""

from __future__ import annotations
import re, sqlite3, uuid, unicodedata
from .base import WorkError, clock, encode, load, suspicious
from .diagnosis import diagnose, error_info
from .quality_signals import assess, signal_info

# Signatures deliberately exclude user-supplied paths, inputs, queries, source, untrusted errors and result values.
_SCHEMA = """
CREATE TABLE IF NOT EXISTS run_notes(
 id INTEGER PRIMARY KEY, at TEXT NOT NULL, run_id TEXT NOT NULL, step INTEGER NOT NULL,
 op TEXT NOT NULL, phase TEXT NOT NULL, code TEXT NOT NULL, severity TEXT NOT NULL,
 origin TEXT NOT NULL, build TEXT NOT NULL, fields TEXT NOT NULL,
 UNIQUE(run_id,step,phase,code));
CREATE INDEX IF NOT EXISTS run_notes_lookup ON run_notes(op, id);
CREATE INDEX IF NOT EXISTS run_notes_runs ON run_notes(run_id, step);
CREATE TABLE IF NOT EXISTS run_feedback(
 id INTEGER PRIMARY KEY, at TEXT NOT NULL, run_id TEXT NOT NULL, step INTEGER NOT NULL,
 op TEXT NOT NULL, reviewer TEXT NOT NULL, rating INTEGER NOT NULL, category TEXT NOT NULL, reason TEXT NOT NULL,
 UNIQUE(run_id,step,reviewer));
CREATE INDEX IF NOT EXISTS run_feedback_lookup ON run_feedback(op, id);
CREATE INDEX IF NOT EXISTS events_run ON events(run_id,id);
"""
CATEGORIES = {
    "wrong": ("结果不符合要求。", "回看验收条件，用已知正确的小样本逐项复核。"),
    "incomplete": ("结果有遗漏。", "按需求逐项确认产物是否齐全，缺失项单独补做。"),
    "slow": ("耗时过长。", "先用小样测量各步骤，复用已验证的中间结果，避免重复渲染或转码。"),
    "quality": ("成品质量未达预期。", "明确缺陷和验收指标，用同一份输入做对照并复测。"),
    "style": ("风格与预期不一致。", "核对风格要求，有同类候选时按相同条件提供匿名对照。"),
    "blur": ("清晰度不足。", "回读输出尺寸，减少重复缩放与有损编解码，预览后再交付。"),
    "audio": ("声音或音画同步有问题。", "检查采样率、轨道起始时间、响度和视频帧数。"),
    "unusable": ("交付物无法使用。", "用目标格式的独立读取工具重新打开并验证产物。"),
    "other": ("调用方补充了复核意见。", "核对本次任务的实际要求和反馈，提出可验证的修正。"),
    "good": ("调用方确认结果可用。", "保留可复用的步骤和验收条件，下次仍应按新输入验证。"),
}
_ACTIONS = {
    "numeric_type": (
        "数字参数以文本形式传入，已无损转换并执行。",
        "按 describe 声明直接传 JSON 数字，不要把数值写成字符串。",
    ),
    "verified_repair": (
        "同一次重试已由明确的质量条件复核。",
        "保留通过检查的做法，不要把这次修复扩展为通用质量结论。",
    ),
    "engine_fallback": (
        "优先引擎执行失败，已改用同组获准的备选实现。",
        "复核备选输出；原引擎恢复后可以重新对照。",
    ),
    "engine_reordered": (
        "同一项目近期的连续故障已由另一实现恢复，临时优先使用该版本。",
        "如结果变差，请记录具体问题并重新盲评。",
    ),
}
_RUN = re.compile(r"[0-9]{8}T[0-9]{6}-[a-f0-9]{12}")
_NOTE_PRIVATE = re.compile(
    r"(?i)(?:[A-Za-z]:[\\/]|[\\/]{2}|(?:^|\s)/(?:[^ \n]+)|(?:https?|ftp|file|data):|www\.|@|[a-z0-9_-]{24,}|\d{7,}|[\x00-\x1f\x7f]|[<>]|\.env\b|\.ssh\b|\b(?:password|credentials?|bearer|auth(?:orization)?|secret|cookies?|token|api[ _-]?key|private[ _-]?key)\b|口令|密码|密钥|秘钥|令牌|凭证)"
)
MAX_ROWS = 3500


def init(db):
    db.executescript(_SCHEMA)


def run_id():
    return clock()[:19].replace("-", "").replace(":", "") + "-" + uuid.uuid4().hex[:12]


def known(op):
    from .catalog import discovery

    return op if isinstance(op, str) and op in discovery() else "workbench"


def clean_reason(text):
    if not isinstance(text, str):
        raise WorkError("invalid_feedback", "反馈原因请使用短句。")
    note = unicodedata.normalize("NFKC", text).strip()
    if len(note) > 240 or suspicious(note) or _NOTE_PRIVATE.search(note):
        raise WorkError("sensitive_data", "请只保留简短的具体质量原因，去除路径、账号、密钥与链接。")
    return note


def _template(phase, code, severity):
    if phase == "quality":
        return signal_info(code)
    if phase == "repair" and code in _ACTIONS:
        pair = _ACTIONS[code]
    elif phase == "feedback" and code in CATEGORIES:
        pair = CATEGORIES[code]
    else:
        return error_info(code)
    return {"code": code, "severity": severity, "reason": pair[0], "advice": pair[1]}


def level(items):
    return next(
        (v for v in ["fail", "warn", "info"] if any(i["severity"] == v for i in items)), "no_signal"
    )


def _fields(op, fields):
    from .catalog import lookup

    row = lookup(op)
    allowed = set(row[0]["inputs"]) if row else set()
    return sorted(allowed.intersection(fields))[:25]


def record(store, rid, step, op, phase, items, origin="python", build="", fields=()):
    if not items:
        return
    if not callable(getattr(type(store), "connection", None)):
        raise sqlite3.NotSupportedError("This event-only storage adapter does not support diagnostic records.")
    op = known(op)
    if not _RUN.fullmatch(rid) or not isinstance(step, int) or not 0 <= step <= 64:
        raise WorkError("invalid_observation", "无效的内部执行编号。")
    via = origin if origin in ("cli", "mcp", "python", "trial") else "python"
    safe_fields = encode(_fields(op, fields))
    stamp = clock()
    with store.connection() as db:
        for item in items:
            tpl = _template(phase, item["code"], item["severity"])
            if not tpl:
                continue
            db.execute(
                "INSERT OR IGNORE INTO run_notes(at,run_id,step,op,phase,code,severity,origin,build,fields) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (stamp, rid, step, op, phase, tpl["code"], tpl["severity"], via, build, safe_fields),
            )
        # Maintain a bounded, indexed set of diagnostic examples separate from long-term lessons.
        db.execute("DELETE FROM run_notes WHERE id <= (SELECT max(id)-? FROM run_notes)", (MAX_ROWS,))


def failure(
    store, exc, op=None, *, phase="preflight", rid=None, step=0, origin="python", build="", cause=None
):
    if isinstance(exc, WorkError) and exc.context.get("diagnosis") and exc.context.get("run_id"):
        return exc
    rid = rid or run_id()
    if isinstance(exc, WorkError):
        err = exc
    else:
        err = WorkError("operation_failed", "操作未完成，详见本地诊断。")
    op = known(op)
    item = diagnose(op, cause if cause is not None else exc)
    err.context.update(run_id=rid, diagnosis=item, phase=phase, step_index=step)
    if op != "workbench":
        err.context.setdefault("operation", op)
    try:
        record(store, rid, step, op, phase, [item], origin, build)
    except (OSError, sqlite3.Error):
        err.context["diagnostics_saved"] = False
    return err


def boundary(err, *, op=None, phase="request", origin="cli", store=None):
    if err.context.get("diagnosis"):
        return err
    try:
        if store is None:
            from .state import Store

            store = Store()
        return failure(store, err, op, phase=phase, origin=origin)
    except (sqlite3.Error, OSError, WorkError):
        err.context["diagnostics_saved"] = False
        return err


def check_quality(store, rid, step, op, result, origin, build):
    signals = assess(op, result)
    if signals:
        record(store, rid, step, op, "quality", signals, origin, build)
    return {"status": level(signals), "signals": signals}


def repaired(store, rid, step, op, code, origin="python", build="", fields=()):
    item = _template("repair", code, "info")
    record(store, rid, step, op, "repair", [item], origin, build, fields)
    return {**item, "fields": _fields(op, fields)}


def numeric_fix(op, params):
    """Only exact decimal integer text on known offline parameters, never approvals, filenames or flags."""
    from .catalog import entry, scopes
    from .base import validate

    spec, _ = entry(op)
    if scopes(spec) or not isinstance(params, dict):
        return params, []
    changed = []
    output = dict(params)
    for key, raw in params.items():
        sc = spec["inputs"].get(key, {})
        if (
            sc.get("type") not in ("integer", "number")
            or sc.get("format")
            or sc.get("enum")
            or not isinstance(raw, str)
        ):
            continue
        if not re.fullmatch(r"(?:0|-?[1-9][0-9]{0,14})", raw):
            continue
        v = int(raw)
        try:
            validate(v, sc)
        except WorkError:
            continue
        output[key] = v
        changed.append(key)
    return output, changed


def feedback(store, rid, rating, category, reason="", step=None, *, reviewer="ai"):
    if (
        not isinstance(rid, str)
        or not _RUN.fullmatch(rid)
        or type(rating) is not int
        or not 1 <= rating <= 5
        or not isinstance(category, str)
        or category not in CATEGORIES
    ):
        raise WorkError("invalid_feedback", "需要真实运行编号、1 到 5 分及支持的问题类型。")
    if reviewer not in ("human", "ai") or (
        step is not None and (type(step) is not int or not 1 <= step <= 64)
    ):
        raise WorkError("invalid_feedback", "请核对反馈来源及步骤号。")
    if category == "good" and rating < 4:
        raise WorkError("invalid_feedback", "低分需要指出具体问题类型。")
    note = clean_reason(reason)
    with store.connection() as con:
        con.execute("BEGIN IMMEDIATE")
        operations = con.execute("SELECT op FROM events WHERE run_id=? ORDER BY id", (rid,)).fetchall()
        if not operations:
            observations = con.execute(
                "SELECT DISTINCT step,op FROM run_notes WHERE run_id=? ORDER BY step", (rid,)
            ).fetchall()
            if not observations:
                raise WorkError("unknown_run", "找不到本机运行记录。请核对 run_id。")
            row = next((r for r in observations if step is None or r["step"] == step), None)
            if row is None:
                raise WorkError("invalid_feedback", "本次记录没有该步骤。")
            n, op = row["step"], row["op"]
        else:
            n = step if step is not None else (1 if len(operations) == 1 else 0)
            if n > len(operations):
                raise WorkError("invalid_feedback", "步骤号超出本次运行范围。")
            op = known(operations[n - 1]["op"]) if n else "workbench"
        con.execute(
            """INSERT INTO run_feedback(at,run_id,step,op,reviewer,rating,category,reason)
                       VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(run_id,step,reviewer)
                       DO UPDATE SET at=excluded.at,rating=excluded.rating,category=excluded.category,reason=excluded.reason""",
            (clock(), rid, n, op, reviewer, rating, category, note),
        )
        row = con.execute(
            "SELECT * FROM run_feedback WHERE run_id=? AND step=? AND reviewer=?", (rid, n, reviewer)
        ).fetchone()
    return dict(row)


def _filters(op, rid):
    if op and known(op) != op:
        raise WorkError("unknown_operation", "请使用已登记的操作名。")
    if rid and not _RUN.fullmatch(rid):
        raise WorkError("invalid_run", "运行编号格式错误。")
    return (op or "", op or "", rid or "", rid or "")


def history(store, op="", rid="", limit=12, feedback_only=False, repairs=False):
    f = _filters(op, rid)
    take = max(1, min(100, int(limit)))
    where = " WHERE (?='' OR op=?) AND (?='' OR run_id=?)"
    with store.connection() as db:
        if feedback_only:
            return [
                dict(r)
                for r in db.execute(
                    "SELECT * FROM run_feedback" + where + " ORDER BY at DESC,id DESC LIMIT ?", (*f, take)
                )
            ]
        sql = "SELECT at,run_id,step,op,phase,code,severity,origin,build,fields FROM run_notes" + where
        if not repairs:
            sql += " AND phase!='repair'"
        sql += " ORDER BY id DESC LIMIT ?"
        rows = []
        for row in db.execute(sql, (*f, take)):
            item = dict(row)
            item.update(_template(item["phase"], item["code"], item["severity"]))
            item["fields"] = load(item["fields"])
            rows.append(item)
        sql = (
            "SELECT at,run_id,step,op,reviewer,rating,category FROM run_feedback"
            + where
            + " AND category!='good' ORDER BY at DESC,id DESC LIMIT ?"
        )
        for row in db.execute(sql, (*f, take)):
            item = dict(row)
            item.update(phase="feedback", origin=item.pop("reviewer"))
            item.update(
                _template("feedback", item.pop("category"), "fail" if row["rating"] <= 2 else "warn")
            )
            rows.append(item)
    return sorted(rows, key=lambda r: r["at"], reverse=True)[:take]


def experience(store, op, limit=4):
    """Only static hints are emitted automatically. Explicit feedback text is never included here."""
    if not callable(getattr(type(store), "connection", None)):
        return []
    items = history(store, op, limit=60, repairs=True)
    hints = {}
    for item in items:
        code = item["code"]
        key = (item["phase"], code)
        if key not in hints:
            hints[key] = {
                "code": code,
                "phase": item["phase"],
                "last_seen": item["at"],
                "count": 0,
                "reason": item["reason"],
                "advice": item["advice"],
                "fields": item.get("fields", []),
            }
        hints[key]["count"] += 1
    return list(hints.values())[:limit]


def recent(store, limit=10):
    with store.connection() as db:
        return [
            dict(r)
            for r in db.execute(
                """SELECT run_id, min(at) AS at, count(*) AS steps,
          sum(ms) AS elapsed_ms, sum(status!='ok') AS execution_errors,
          (SELECT count(DISTINCT n.step) FROM run_notes n WHERE n.run_id=e.run_id AND n.phase IN ('quality','trial_check','recipe_check') AND n.severity='fail') AS failed_checks,
          (SELECT count(*) FROM run_notes n WHERE n.run_id=e.run_id AND n.phase='repair') AS repairs
          FROM events e GROUP BY run_id ORDER BY max(id) DESC LIMIT ?""",
                (max(1, min(100, limit)),),
            )
        ]


def insights(store, op=""):
    notes = history(store, op, limit=100, repairs=True)
    top = {}
    for item in notes:
        k = (item["op"], item["code"])
        top.setdefault(
            k,
            {
                "op": item["op"],
                "code": item["code"],
                "phase": item["phase"],
                "reason": item["reason"],
                "advice": item["advice"],
                "last_at": item["at"],
                "count": 0,
            },
        )
        top[k]["count"] += 1
    return {
        "recent_notes": len(notes),
        "patterns": sorted(top.values(), key=lambda x: -x["count"])[:12],
        "executions": recent(store, 8) if not op else [],
        "scope": "last_100_observations",
    }
