"""Portable, transactional history. No raw parameters, project files or tokens in telemetry."""

from __future__ import annotations
import sqlite3, socket, os, getpass, re
from contextlib import contextmanager
from pathlib import Path
from .base import ROOT, clock, WorkError, digest, suspicious, encode, load

INIT = """
CREATE TABLE IF NOT EXISTS events(
  id INTEGER PRIMARY KEY, at TEXT, run_id TEXT, op TEXT, status TEXT, ms INTEGER, shape TEXT, build TEXT);
CREATE INDEX IF NOT EXISTS e_op ON events(op,status);
CREATE TABLE IF NOT EXISTS lessons(
  id INTEGER PRIMARY KEY, at TEXT, op TEXT, lesson TEXT, evidence TEXT,
  replaces INTEGER UNIQUE REFERENCES lessons(id));
CREATE TABLE IF NOT EXISTS consents(
  subject TEXT, scope TEXT, at TEXT, PRIMARY KEY(subject,scope));
CREATE TABLE IF NOT EXISTS choices(
  id INTEGER PRIMARY KEY, at TEXT, family TEXT, winners TEXT, evidence TEXT,
  reason TEXT, previous INTEGER REFERENCES choices(id), scores TEXT);
CREATE TABLE IF NOT EXISTS checks(
  task TEXT PRIMARY KEY, at TEXT, summary TEXT);
"""


class Store:
    def __init__(self, home=None):
        self.home = Path(home or os.environ.get("AIWB_HOME") or ROOT / "state").resolve()
        self.home.mkdir(parents=True, exist_ok=True)
        self.db = self.home / "experience.sqlite3"
        with self.connection() as db:
            db.executescript(INIT)
            from .learning import init
            from .measurement import init as init_measurement

            init(db)
            init_measurement(db)

    @contextmanager
    def connection(self):
        con = sqlite3.connect(self.db, timeout=12)
        con.row_factory = sqlite3.Row
        try:
            con.execute("PRAGMA trusted_schema = OFF")
            con.execute("PRAGMA foreign_keys = ON")
            with con:
                yield con
        finally:
            con.close()

    def scope_id(self, ws):
        return digest([socket.gethostname(), getpass.getuser(), os.path.normcase(str(Path(ws).resolve()))])

    def grants(self, ws):
        with self.connection() as con:
            return {
                r[0]
                for r in con.execute("SELECT scope FROM consents WHERE subject=?", (self.scope_id(ws),))
            }

    def authorize(self, ws, scope, enable):
        if scope not in {"network", "trusted"}:
            raise WorkError("invalid_scope", "可选范围为 network 或 trusted。")
        key = self.scope_id(ws)
        with self.connection() as con:
            if enable:
                con.execute("INSERT OR REPLACE INTO consents VALUES(?,?,?)", (key, scope, clock()))
            else:
                con.execute("DELETE FROM consents WHERE subject=? AND scope=?", (key, scope))
        return sorted(self.grants(ws))

    def event(self, run, op, status, ms, params, build, *, observation=None):
        # Only parameter names defined by a registered operation, never values.
        shape = encode(sorted(k for k in params if re.fullmatch("[a-zA-Z0-9_]{1,48}", k)))
        with self.connection() as con:
            con.execute(
                "INSERT INTO events(at,run_id,op,status,ms,shape,build) VALUES(?,?,?,?,?,?,?)",
                (clock(), run, op, status, max(0, int(ms)), shape, build),
            )
            if observation is not None:
                step, verdict, reused = observation
                con.execute(
                    "INSERT INTO outcomes_v12 VALUES(?,?,?,?,?,?,?,?)",
                    (run, step, op, build, verdict, ms, int(reused), clock()),
                )

    def stats(self):
        with self.connection() as con:
            return {
                row["op"]: {k: v for k, v in dict(row).items() if k != "op"}
                for row in con.execute("""SELECT op, count(*) AS calls, sum(status='ok') AS success,
                         min(CASE WHEN status='ok' THEN ms END) AS fastest_ms,
                         round(avg(CASE WHEN status='ok' THEN ms END),2) AS mean_ms,
                         max(at) AS last_run FROM events GROUP BY op ORDER BY op""")
            }

    def learn(self, op, lesson, evidence="", replaces=None):
        if not isinstance(op, str) or not re.fullmatch(r"[a-z][a-z0-9_.-]{0,96}", op):
            raise WorkError("invalid_subject", "经验主题需使用操作名或简短英文标识。")
        if (
            not isinstance(lesson, str)
            or not lesson.strip()
            or not isinstance(evidence, str)
            or len(lesson) > 2400
            or len(evidence) > 500
        ):
            raise WorkError("invalid_lesson", "请使用简短经验和可复核的证据编号。")
        if suspicious(lesson + " " + evidence) or re.search(
            r"(?i)(?:[A-Z]:[\\/](?:Users|Documents)|[\\/](?:home|Users)[\\/][^/\\\s]+|[\w.+-]+@[\w.-]+\.[A-Za-z]{2,})",
            lesson + " " + evidence,
        ):
            raise WorkError("sensitive_data", "请先移除密钥、个人路径、账号及敏感信息。")
        with self.connection() as con:
            con.execute("BEGIN IMMEDIATE")
            if (
                replaces is not None
                and not con.execute(
                    """SELECT 1 FROM lessons a WHERE a.id=? AND a.op=?
                   AND NOT EXISTS(SELECT 1 FROM lessons b WHERE b.replaces=a.id)""",
                    (replaces, op),
                ).fetchone()
            ):
                raise WorkError("lesson_conflict", "只能替换同一主题的当前版本。")
            cur = con.execute(
                "INSERT INTO lessons(at,op,lesson,evidence,replaces) VALUES(?,?,?,?,?)",
                (clock(), op, lesson.strip(), evidence.strip(), replaces),
            )
            return dict(con.execute("SELECT * FROM lessons WHERE id=?", (cur.lastrowid,)).fetchone())

    def recall(self, query="", all_versions=False, limit=20):
        with self.connection() as con:
            rows = con.execute(
                """SELECT * FROM lessons a WHERE (? OR NOT EXISTS(
                SELECT 1 FROM lessons b WHERE b.replaces=a.id))
                AND (instr(lower(a.op),lower(?)) OR instr(lower(a.lesson),lower(?)))
                ORDER BY a.id DESC LIMIT ?""",
                (bool(all_versions), query, query, max(1, min(500, limit))),
            )
            return [dict(row) for row in rows]

    def choices(self, family="", limit=100):
        with self.connection() as con:
            rows = con.execute(
                "SELECT * FROM choices WHERE family=? OR ?='' ORDER BY id DESC LIMIT ?",
                (family, family, limit),
            )
            return [dict(dict(r), winners=load(r["winners"]), scores=load(r["scores"])) for r in rows]

    def choose(self, family, winners, evidence, reason, scores=None, expected=None):
        if not 1 <= len(winners) <= 10 or len(set(winners)) != len(winners):
            raise WorkError("invalid_choice", "必须保留 1 至 10 个不同的候选。")
        with self.connection() as con:
            con.execute("BEGIN IMMEDIATE")
            last = con.execute("SELECT max(id) FROM choices WHERE family=?", (family,)).fetchone()[0]
            if expected is not None and (last or 0) != expected:
                raise WorkError("choice_conflict", "默认项已改变，请用最新状态重新评选。")
            cur = con.execute(
                "INSERT INTO choices(at,family,winners,evidence,reason,previous,scores) VALUES(?,?,?,?,?,?,?)",
                (clock(), family, encode(winners), evidence, reason, last, encode(scores or {})),
            )
            row = con.execute("SELECT * FROM choices WHERE id=?", (cur.lastrowid,)).fetchone()
            return dict(dict(row), winners=load(row["winners"]), scores=load(row["scores"]))

    def check(self, task, data=None):
        with self.connection() as con:
            if data is not None:
                con.execute("INSERT OR REPLACE INTO checks VALUES(?,?,?)", (task, clock(), encode(data)))
            row = con.execute("SELECT * FROM checks WHERE task=?", (task,)).fetchone()
            return {"at": row["at"], "summary": load(row["summary"])} if row else {}
