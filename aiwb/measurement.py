"""Anonymous local evidence for future forecasts. Never train on generated plans or read raw task values."""

from __future__ import annotations
import sqlite3
import statistics
from collections import Counter
from .base import WorkError, clock, digest, VERSION

_SCHEMA = """
CREATE TABLE IF NOT EXISTS outcomes_v12(
 run_id TEXT NOT NULL,step INTEGER NOT NULL,op TEXT NOT NULL,build TEXT NOT NULL,
 evidence TEXT NOT NULL,ms INTEGER NOT NULL,reused INTEGER NOT NULL,at TEXT NOT NULL,
 PRIMARY KEY(run_id,step));
CREATE INDEX IF NOT EXISTS q12_op ON outcomes_v12(op,build,at);
CREATE TABLE IF NOT EXISTS reported_usage_v12(
 run_id TEXT PRIMARY KEY,host_tokens INTEGER NOT NULL,at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS events_op_build ON events(op,build,id);
CREATE TABLE IF NOT EXISTS timings_v12(run_id TEXT PRIMARY KEY, pattern TEXT NOT NULL, elapsed_ms REAL NOT NULL, at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS q12_timing ON timings_v12(pattern,at);
"""


def init(db):
    db.executescript(_SCHEMA)


def evidence(op, result, review):
    """A positive marker is scoped to its named check. No finding does not imply quality."""
    if review["status"] == "fail":
        return "failed"
    if review["status"] == "warn":
        return "review"
    fields = {
        "qr.segno": "verified",
        "qr.qrcode": "verified",
        "barcode.create": "verified",
        "defense.checksum": "matched",
        "data.validate": "valid",
        "comfy.validate": "valid",
        "sound.normalize": "within_target",
        "sound.dialogue": "within_target",
        "post.subtitle_qc": "passed",
        "defense.policy": "passed",
        "defense.sarif": "passed",
        "webqa.static": "passed",
        "webqa.browser": "passed",
        "freecad.enclosure": "valid",
        "freecad.angle_support": "valid",
        "freecad.step_convert": "valid",
        "freecad.step_inspect": "valid",
        "quality.ruff_check": "clean",
    }
    if op in fields and result.get(fields[op]) is True:
        return "checked"
    if op.startswith(("appqa.", "nativeqa.")) and result.get("verdict") == "pass":
        return "checked"
    if (
        op == "game.level_check"
        and result.get("solvable") is True
        and (result.get("simulation") or {}).get("state") == "won"
    ):
        return "checked"
    return "unassessed"


def remember(store, run_id, step, op, build, verdict, ms, reused):
    if not callable(getattr(type(store), "connection", None)):
        return False
    try:
        with store.connection() as db:
            db.execute(
                "INSERT OR IGNORE INTO outcomes_v12 VALUES (?,?,?,?,?,?,?,?)",
                (run_id, step, op, build, verdict, ms, int(reused), clock()),
            )
        return True
    except (sqlite3.Error, OSError):
        return False


def log_step(store, run_id, step, op, build, verdict, ms, reused, status, params):
    """Modern stores atomically commit event and evidence. Old adapters retain their original event protocol."""
    try:
        from .state import Store

        if isinstance(store, Store):
            store.event(run_id, op, status, ms, params, build, observation=(step, verdict, reused))
            return True
        store.event(run_id, op, status, ms, params, build)
        return False
    except (sqlite3.Error, OSError):
        return False


def mark_failure(store, run_id, step):
    if not callable(getattr(type(store), "connection", None)):
        return False
    try:
        with store.connection() as db:
            db.execute(
                "UPDATE outcomes_v12 SET evidence='failed' WHERE run_id=? AND step=?", (run_id, step)
            )
            db.execute("DELETE FROM timings_v12 WHERE run_id=?", (run_id,))
        return True
    except (sqlite3.Error, OSError):
        return False


def pattern(steps, records):
    """Bucket work size. Do not persist user values, filenames, prompts, or hashes of input content."""
    signature = []
    for step, row in zip(steps, records):
        p = step.get("params", {})
        shape = []
        for k, v in sorted(p.items()):
            if not isinstance(k, str) or len(k) > 50:
                continue
            if k in (
                "width",
                "height",
                "size",
                "scale",
                "frame_count",
                "fps",
                "columns",
                "rows",
                "count",
                "duration_s",
            ) and type(v) in (int, float):
                shape.append([k, "number", round(v, 2)])
            elif isinstance(v, (list, dict)):
                shape.append([k, "collection", len(v).bit_length()])
            elif isinstance(v, str) and k in ("text", "context", "task"):
                shape.append([k, "characters", len(v).bit_length()])
            elif isinstance(v, str) and v.startswith("$"):
                shape.append([k, "upstream"])
            else:
                shape.append([k, type(v).__name__])
        signature.append((row["op"], row["build"], row.get("reuse_candidate"), shape))
    return digest([VERSION, signature])


def log_time(store, run_id, pattern_id, elapsed_ms):
    if not callable(getattr(type(store), "connection", None)):
        return False
    try:
        with store.connection() as db:
            db.execute(
                "INSERT OR IGNORE INTO timings_v12 VALUES(?,?,?,?)",
                (run_id, pattern_id, elapsed_ms, clock()),
            )
        return True
    except (sqlite3.Error, OSError):
        return False


def report_usage(store, run_id, host_tokens):
    from .learning import _RUN

    if (
        type(host_tokens) is not int
        or not 0 <= host_tokens <= 10**12
        or not isinstance(run_id, str)
        or not _RUN.fullmatch(run_id)
    ):
        raise WorkError("invalid_params", "请提供已有运行编号和宿主实际报告的非负总 token 数。")
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        if not db.execute("SELECT 1 FROM events WHERE run_id=? LIMIT 1", (run_id,)).fetchone():
            raise WorkError("unknown_run", "没有找到对应的执行记录。")
        db.execute(
            "INSERT INTO reported_usage_v12 VALUES (?,?,?) ON CONFLICT(run_id) DO UPDATE SET host_tokens=excluded.host_tokens,at=excluded.at",
            (run_id, host_tokens, clock()),
        )
    return dict(run_id=run_id, host_tokens=host_tokens, source="operator_report", scope="whole_run")


def summary(store, op=None):
    if op:
        from .catalog import entry

        entry(op)
    where = " WHERE op=?" if op else ""
    args = (op,) if op else ()
    with store.connection() as db:
        numbers = db.execute(
            """SELECT COUNT(*),COUNT(DISTINCT run_id),COALESCE(SUM(reused),0),
                      COALESCE(SUM(evidence='checked'),0),COALESCE(SUM(evidence='review'),0),
                      COALESCE(SUM(evidence='failed'),0),COALESCE(SUM(evidence='unassessed'),0),COALESCE(SUM(ms),0)
                      ,COALESCE(SUM(evidence='not_run'),0) FROM outcomes_v12"""
            + where,
            args,
        ).fetchone()
        usage = db.execute(
            "SELECT count(*), count(u.run_id), sum(u.host_tokens) FROM (SELECT DISTINCT run_id FROM events"
            + where
            + ") r LEFT JOIN reported_usage_v12 u USING(run_id)",
            args,
        ).fetchone()
    return {
        "observed": {
            "steps": numbers[0],
            "runs": numbers[1],
            "executions": numbers[0] - numbers[2] - numbers[8],
            "not_run": numbers[8],
            "reused": numbers[2],
            "checked": numbers[3],
            "review": numbers[4],
            "failed": numbers[5],
            "unassessed": numbers[6],
            "step_ms": numbers[7],
            "reported_runs": usage[1],
            "unmetered_runs": usage[0] - usage[1],
            "reported_host_tokens": usage[2],
        },
        "coverage": "步骤计数自 1.2 开始。额度只汇总人工回填的整轮 token，跨操作不可相加。",
    }


def _median(times):
    return round(statistics.median(times), 1) if times else None


class History:
    """One read transaction per forecast. A bounded window and a per-plan memo keep the estimator inexpensive."""

    def __init__(self, store):
        self.store = store
        self.db = None
        self.ctx = None
        self.cache = {}

    def __enter__(self):
        if callable(getattr(type(self.store), "connection", None)):
            try:
                self.ctx = self.store.connection()
                self.db = self.ctx.__enter__()
            except (sqlite3.Error, OSError):
                self.ctx = None
        return self

    def __exit__(self, *exc):
        if self.ctx:
            self.ctx.__exit__(*exc)

    def for_op(self, op, build):
        key = (op, build)
        if key not in self.cache:
            try:
                self.cache[key] = self._read(op, build)
            except (sqlite3.Error, OSError):
                self.cache[key] = self.empty("history_unavailable")
        return self.cache[key]

    def time_for(self, signature):
        if self.db is None:
            return None, 0, None
        try:
            rows = self.db.execute(
                """SELECT t.elapsed_ms, u.host_tokens FROM timings_v12 t
                        LEFT JOIN reported_usage_v12 u ON t.run_id=u.run_id
                        WHERE pattern=? ORDER BY t.at DESC LIMIT 24""",
                (signature,),
            ).fetchall()
            samples = [r["elapsed_ms"] for r in rows]
            return (
                round(statistics.median(samples), 2) if samples else None,
                len(samples),
                _median([r["host_tokens"] for r in rows if r["host_tokens"] is not None]),
            )
        except (sqlite3.Error, OSError):
            return None, 0, None

    @staticmethod
    def empty(source="no_samples"):
        return dict(
            samples=0,
            checked=0,
            failed=0,
            review=0,
            unassessed=0,
            median_ms=None,
            source=source,
            low_feedback=0,
            positive_human=0,
            issues=[],
        )

    def _read(self, op, build):
        if self.db is None:
            return self.empty("history_unavailable")
        db = self.db
        rows = db.execute(
            """SELECT run_id,step,evidence,ms FROM outcomes_v12
          WHERE op=? AND build=? AND (reused=0 OR evidence IN ('failed','review')) AND evidence!='not_run'
          ORDER BY at DESC,rowid DESC LIMIT 32""",
            (op, build),
        ).fetchall()
        # Legacy events give useful time and technical failures only. Never infer accepted outcomes from ok.
        legacy = False
        if not rows:
            legacy = True
            rows = db.execute(
                """SELECT e.run_id,0 AS step,CASE WHEN status='ok' THEN 'unassessed' ELSE 'failed' END AS evidence,ms
                FROM events e WHERE op=? AND build=? AND NOT EXISTS
                (SELECT 1 FROM outcomes_v12 o WHERE o.run_id=e.run_id)
                ORDER BY e.id DESC LIMIT 32""",
                (op, build),
            ).fetchall()
        counts = Counter(r["evidence"] for r in rows)
        times = [r["ms"] for r in rows if r["evidence"] not in ("failed", "review")]
        info = self.empty("legacy_timing" if legacy and rows else "observations" if rows else "no_samples")
        info.update(samples=len(rows), median_ms=_median(times))
        for k in ("checked", "failed", "review", "unassessed"):
            info[k] = counts[k]
        if times:
            info["timed"] = len(times)
        # Use aggregate feedback only. No notes or absolute paths enter a plan.
        if rows:
            ids = list(dict.fromkeys(r["run_id"] for r in rows))
            mask = ",".join("?" for i in ids)
            ratings = db.execute(
                f"SELECT run_id,step,reviewer,rating,category FROM run_feedback WHERE op=? AND run_id IN ({mask})",
                (op, *ids),
            ).fetchall()
            pairs = {(r["run_id"], r["step"]) for r in rows}
            if not legacy:
                pairs.update(
                    (r[0], r[1])
                    for r in db.execute(
                        f"SELECT run_id,step FROM outcomes_v12 WHERE op=? AND build=? AND reused=1 AND run_id IN ({mask})",
                        (op, build, *ids),
                    )
                )
            ratings = [q for q in ratings if legacy or (q["run_id"], q["step"]) in pairs]
            info["low_feedback"] = sum(q["rating"] <= 2 for q in ratings)
            info["positive_human"] = sum(
                q["reviewer"] == "human" and q["rating"] >= 4 and q["category"] == "good" for q in ratings
            )
            observed = db.execute(
                f"""SELECT u.host_tokens FROM reported_usage_v12 u
                WHERE u.run_id IN ({mask}) AND (SELECT count(*) FROM events e WHERE e.run_id=u.run_id)=1""",
                ids,
            ).fetchall()
            if observed:
                info.update(
                    reported_samples=len(observed), median_reported_tokens=_median([r[0] for r in observed])
                )
        from .learning import _template, CATEGORIES

        issues = db.execute(
            """SELECT phase,code,severity,count(*) AS cnt FROM
          (SELECT phase,code,severity FROM run_notes WHERE op=? AND phase!='repair'
           AND (build=? OR build='') AND severity IN ('fail','warn') ORDER BY id DESC LIMIT 24)
          GROUP BY phase,code,severity ORDER BY cnt DESC,code LIMIT 2""",
            (op, build),
        ).fetchall()
        for item in issues:
            signal = _template(item["phase"], item["code"], item["severity"])
            if signal:
                info["issues"].append({k: signal[k] for k in ("code", "advice")})
        if rows:
            for q in ratings:
                if q["category"] in CATEGORIES and q["category"] != "good":
                    info["issues"].append({"code": q["category"], "advice": CATEGORIES[q["category"]][1]})
                    break
        return info
