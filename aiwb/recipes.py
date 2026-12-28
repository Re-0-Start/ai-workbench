"""Local, versioned recipes. Only the unbound, declarative graph enters the library."""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
import re

from .base import (
    MAX_JSON,
    ROOT,
    WorkError,
    clock,
    digest,
    encode,
    load,
    local_path,
    read_json,
    save,
    suspicious,
    validate,
)
from .catalog import entry, find, scopes
from .engine import REF, Runner, ensure_scope
from .state import Store


_TYPES = {"array", "boolean", "directory", "file", "integer", "number", "object", "string"}
_RESERVED = re.compile(
    r"(?:^|[-_])(?:api[-_]?key|password|passwd|secret|cookie|credentials?|authorization|"
    r"bearer|token|email|phone|account|private[-_]?key)(?:$|[-_])|(?:\d[-_]*){6}|"
    r"(?:^|[-_])(?:akia[a-z0-9]{12}|sk[-_](?:live|test|proj)[-_])"
)
_TABLE = """
CREATE TABLE IF NOT EXISTS recipe_revisions(
    name TEXT NOT NULL, revision INTEGER NOT NULL, at TEXT NOT NULL,
    previous INTEGER, restored_from INTEGER,
    trial_run TEXT NOT NULL, sha256 TEXT NOT NULL, definition TEXT NOT NULL,
    PRIMARY KEY (name, revision),
    FOREIGN KEY (name, previous) REFERENCES recipe_revisions(name, revision),
    FOREIGN KEY (name, restored_from) REFERENCES recipe_revisions(name, revision)
)
"""


def _require(condition, message):
    if not condition:
        raise WorkError("invalid_recipe", message)


def _identifier(name, *, recipe=False):
    pattern = r"[a-z][a-z0-9_-]{0,47}" if recipe else r"[a-z][a-z0-9_]{0,39}"
    _require(
        isinstance(name, str)
        and re.fullmatch(pattern, name)
        and not suspicious(name)
        and not _RESERVED.search(name),
        "请使用简短的小写英文标识，勿含路径、账号、个人信息或凭证。",
    )


def _snapshot(data, maximum, *, literal=False):
    """Copy strict JSON before a potentially slow trial. Reject implicit type coercion."""

    def copy(value, depth=0):
        _require(depth <= 64, "输入值嵌套过深。")
        if type(value) is list:
            return [copy(v, depth + 1) for v in value]
        if type(value) is dict:
            _require(all(type(k) is str for k in value), "JSON 键应为字符串。")
            return {k: copy(v, depth + 1) for k, v in value.items()}
        _require(value is None or type(value) in (bool, int, float, str), "仅接受标准 JSON 数据。")
        # Runner.visit unescapes one '$'. Never interpret input data as a graph edge.
        if literal and type(value) is str and value.startswith("$"):
            return "$" + value
        return value

    try:
        result = copy(data)
        raw = encode(result).encode("utf-8")
    except (ValueError, TypeError, RecursionError):
        raise WorkError("invalid_json", "仅支持有限数值和有效的 UTF-8 JSON 数据。") from None
    _require(len(raw) <= maximum, "配方或参数超出大小限制。")
    return result


def _reference(value, outputs):
    match = REF.fullmatch(value) if isinstance(value, str) else None
    _require(match and match[2] in outputs.get(match[1], ()), "仅可引用此前步骤已声明的输出。")
    return match.groups()


def _template(value, schema, inputs, used, outputs, depth=0):
    """Permit schema-defined containers, whole typed holes and prior output references."""
    _require(depth <= 32, "参数嵌套过深。")
    if isinstance(value, str):
        _reference(value, outputs)
    elif isinstance(value, dict) and set(value) == {"$input"}:
        key = value["$input"]
        _require(isinstance(key, str) and key in inputs, "占位符应指向已声明的输入。")
        fmt = schema.get("format")
        typ = fmt if fmt in ("file", "directory") else schema.get("type")
        _require(
            inputs[key] == typ or (inputs[key] == "integer" and typ == "number"),
            "占位符类型与目标操作参数不兼容。",
        )
        used.add(key)
    elif isinstance(value, dict) and value and schema.get("type") == "object":
        props = schema.get("properties", {})
        _require(value.keys() <= props.keys(), "对象只可使用操作声明的属性，动态对象请整体传入。")
        for key, child in value.items():
            _template(child, props[key], inputs, used, outputs, depth + 1)
    elif isinstance(value, list) and value and schema.get("type") == "array":
        for child in value:
            _template(child, schema.get("items", {}), inputs, used, outputs, depth + 1)
    else:
        raise WorkError("invalid_recipe", "实际数据请用 $input 占位符传入，不可写入配方。")


def _validate(doc):
    _require(
        isinstance(doc, dict) and set(doc) <= {"inputs", "steps", "checks"},
        "配方仅接受 inputs、steps 和可选的 checks。",
    )
    inputs, steps, checks = doc.get("inputs"), doc.get("steps"), doc.get("checks", [])
    _require(isinstance(inputs, dict) and 1 <= len(inputs) <= 128, "请声明 1 至 128 个输入。")
    for key, typ in inputs.items():
        _identifier(key)
        _require(isinstance(typ, str) and typ in _TYPES, "未知的配方输入类型。")
    _require(isinstance(steps, list) and 1 <= len(steps) <= 64, "配方需包含 1 至 64 步。")
    used, outputs = set(), {}
    for step in steps:
        _require(
            isinstance(step, dict) and set(step) <= {"id", "op", "params"}, "步骤仅接受 id、op 和 params。"
        )
        sid, op, params = step.get("id"), step.get("op"), step.get("params", {})
        _identifier(sid)
        _require(
            sid not in outputs
            and isinstance(op, str)
            and re.fullmatch(r"[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)+", op),
            "步骤标识重复或操作编号无效。",
        )
        spec, _ = entry(op)
        if scopes(spec):
            raise WorkError("recipe_scope", "配方仅支持离线且无需执行受信任项目的操作。", operation=op)
        ensure_scope(spec, set())
        _require(
            isinstance(params, dict)
            and params.keys() <= spec["inputs"].keys()
            and all(k in params or "default" in spec["inputs"][k] for k in spec["required"]),
            "步骤参数必须与操作的 inputs 一致。",
        )
        for key, value in params.items():
            _template(value, spec["inputs"][key], inputs, used, outputs)
        outputs[sid] = spec["outputs"]
    _require(used == inputs.keys(), "请移除未使用的输入。")
    _require(isinstance(checks, list) and len(checks) <= 64, "checks 应为最多 64 个输出引用。")
    for check in checks:
        _reference(check, outputs)
    _require(len(set(checks)) == len(checks), "checks 不可重复。")


def bind_steps(doc, values):
    _validate(doc)
    data = _snapshot(values, MAX_JSON, literal=True)
    if not isinstance(data, dict) or data.keys() != doc["inputs"].keys():
        raise WorkError("invalid_params", "请准确提供配方声明的全部输入。", inputs=doc["inputs"])
    for key, typ in doc["inputs"].items():
        base_type = "string" if typ in ("file", "directory") else typ
        validate(data[key], {"type": base_type, "additionalProperties": True}, key)
    sizes = {k: len(encode(v).encode("utf-8")) for k, v in data.items()}
    budget = MAX_JSON

    def bind(value):
        nonlocal budget
        if isinstance(value, dict):
            if set(value) == {"$input"}:
                key = value["$input"]
                budget -= sizes[key]
                _require(budget >= 0, "展开后的参数总量超过 8 MiB。")
                return data[key]
            return {k: bind(v) for k, v in value.items()}
        if isinstance(value, list):
            return [bind(v) for v in value]
        return value

    return bind(doc["steps"])


def _execute(runner, doc, values):
    report = runner.flow({"steps": bind_steps(doc, values)})
    if report.get("ok") is not True:
        raise WorkError("recipe_failed", "工作流没有成功完成。")
    results = {s["id"]: s["result"] for s in report["steps"]}
    for check in doc.get("checks", []):
        sid, field = REF.fullmatch(check).groups()
        if results.get(sid, {}).get(field) is not True:
            from .learning import failure

            failed = WorkError(
                "recipe_check_failed", "指定的结果检查未通过。", check=check, receipt=report["receipt"]
            )
            number = next(i for i, s in enumerate(report["steps"], 1) if s["id"] == sid)
            from .measurement import mark_failure

            saved = mark_failure(runner.store, report["run_id"], number)
            try:
                receipt = read_json(report["receipt"])
                receipt.update(
                    ok=False, quality_status="fail", acceptance={"passed": False, "failed_step": number}
                )
                receipt["steps"][number - 1]["evidence"] = "failed"
                receipt["diagnostics_saved"] = receipt.get("diagnostics_saved", True) and saved
                save(report["receipt"], receipt)
            except (OSError, WorkError, KeyError, IndexError):
                saved = False
            if not saved:
                failed.context["diagnostics_saved"] = False
            raise failure(
                runner.store,
                failed,
                report["steps"][number - 1]["op"],
                phase="recipe_check",
                rid=report["run_id"],
                step=number,
                origin=runner.origin,
            )
    return report


@contextmanager
def _connection(store, *, write=False):
    with store.connection() as db:
        db.execute(_TABLE)
        if write:
            db.execute("BEGIN IMMEDIATE")
        yield db


def _current(db, name):
    return db.execute(
        "SELECT * FROM recipe_revisions WHERE name=? ORDER BY revision DESC LIMIT 1", (name,)
    ).fetchone()


def _expect(row, expected):
    current = row["revision"] if row else 0
    if expected is not None and (type(expected) is not int or expected != current):
        raise WorkError("recipe_conflict", "配方版本已变化，请查阅当前版本。", current=current)
    return current


def _record(row):
    if row is None:
        raise WorkError("recipe_not_found", "未找到指定配方或版本。")
    info = dict(row)
    definition = load(info.pop("definition"))
    if digest(definition) != info["sha256"]:
        raise WorkError("recipe_changed", "配方内容与登记摘要不一致。")
    info.update(
        inputs=definition["inputs"],
        operations=[s["op"] for s in definition["steps"]],
        checks=definition.get("checks", []),
    )
    return {"recipe": info, "definition": definition}


def _insert(db, name, revision, previous, doc, run_id, restored_from=None):
    db.execute(
        """INSERT INTO recipe_revisions
               (name, revision, at, previous, restored_from, trial_run, sha256, definition)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (name, revision, clock(), previous, restored_from, run_id, digest(doc), encode(doc)),
    )
    return _record(_current(db, name))["recipe"]


def try_recipe(runner, definition, values):
    return _execute(runner, _snapshot(definition, 128 * 1024), values)


def save_recipe(runner, name, definition, values, expected=None):
    """Test on real local data outside the write lock, then atomically compare and append."""
    _identifier(name, recipe=True)
    doc = _snapshot(definition, 128 * 1024)
    with _connection(runner.store) as db:
        base = _expect(_current(db, name), expected)
    report = _execute(runner, doc, values)
    with _connection(runner.store, write=True) as db:
        head = _current(db, name)
        _expect(head, base)
        previous = (head["restored_from"] or base) if head else None
        info = _insert(db, name, base + 1, previous, doc, report["run_id"])
    return {"recipe": info, "trial": {k: report[k] for k in ("run_id", "receipt", "output")}}


def show_recipe(store, name, revision=None):
    _identifier(name, recipe=True)
    with _connection(store) as db:
        if revision is None:
            return _record(_current(db, name))
        _require(type(revision) is int and 0 < revision < 2**63, "请指定有效版本号。")
        return _record(
            db.execute(
                "SELECT * FROM recipe_revisions WHERE name=? AND revision=?", (name, revision)
            ).fetchone()
        )


def recipe_history(store, name):
    _identifier(name, recipe=True)
    with _connection(store) as db:
        rows = db.execute("SELECT * FROM recipe_revisions WHERE name=? ORDER BY revision DESC", (name,))
        return [_record(row)["recipe"] for row in rows]


def library_list(store, query=""):
    """Recall current definitions by name, operation or bilingual operation search."""
    _require(isinstance(query, str) and len(query) <= 1024, "请提供简短的检索词。")
    q = query.strip().casefold()
    with _connection(store) as db:
        rows = db.execute("""SELECT r.* FROM recipe_revisions r
                          JOIN (SELECT name, MAX(revision) AS revision FROM recipe_revisions GROUP BY name)
                          USING(name, revision) ORDER BY name""")
        items = [_record(row)["recipe"] for row in rows]
    if not q or not items:
        return items
    rank = {r["id"]: i for i, r in enumerate(find(q, 5000))}
    found = []
    for item in items:
        name, ops = item["name"], item["operations"]
        score = min(rank.get(op, len(rank)) for op in ops)
        if q in name or q in ops or score < len(rank):
            found.append(((name != q, q not in name, q not in ops, score, name), item))
    return [item for _, item in sorted(found)]


def run_recipe(runner, name, values):
    saved = show_recipe(runner.store, name)
    return {**_execute(runner, saved["definition"], values), "recipe": saved["recipe"]}


def rollback_recipe(store, name, expected=None):
    """Append a restoration. Following the prior trial's parent avoids rollback ping-pong."""
    _identifier(name, recipe=True)
    with _connection(store, write=True) as db:
        head = _current(db, name)
        base = _expect(head, expected)
        previous = _record(head)["recipe"]["previous"]
        if previous is None:
            raise WorkError("no_previous", "当前已是最早的可恢复版本。")
        record = _record(
            db.execute(
                "SELECT * FROM recipe_revisions WHERE name=? AND revision=?", (name, previous)
            ).fetchone()
        )
        target = record["recipe"]
        _validate(record["definition"])
        info = _insert(
            db,
            name,
            base + 1,
            target["previous"],
            record["definition"],
            target["trial_run"],
            restored_from=previous,
        )
    return {"recipe": info}


def register(sub):
    from .cli import location, params, payload

    def execute(a):
        runner = Runner(a.workspace, a.out_root, origin="cli", adaptive=not a.strict)
        roots = [Path.cwd().resolve(), runner.workspace, ROOT]
        values = read_json(local_path(a.params, roots)) if a.params else params(a)
        if a.command == "recipe-run":
            return run_recipe(runner, a.name, values)
        doc = read_json(local_path(a.file, roots))
        if a.command == "recipe-try":
            return try_recipe(runner, doc, values)
        return save_recipe(runner, a.name, doc, values, a.expected)

    for command, help_text in (
        ("recipe-try", "Test a local recipe on real inputs without saving"),
        ("recipe-save", "Test a recipe and activate only on success"),
        ("recipe-run", "Run the active recipe with fresh inputs"),
    ):
        p = sub.add_parser(command, help=help_text)
        if command != "recipe-try":
            p.add_argument("name")
        if command != "recipe-run":
            p.add_argument("file", help="Unbound recipe JSON file")
        if command == "recipe-save":
            p.add_argument("--expected", type=int, help="Current revision, or 0 for create-only")
        payload(p)
        location(p, False)
        p.add_argument("--out-root", help="Local parent directory for new output runs")
        p.add_argument("--strict", action="store_true")
        p.add_argument("--compact", action="store_true")
        p.set_defaults(handler=execute)

    p = sub.add_parser("recipes", help="Find active recipes by name, operation or topic")
    p.add_argument("query", nargs="?", default="")
    p.set_defaults(handler=lambda a: {"recipes": library_list(Store(), a.query)})
    p = sub.add_parser("recipe-show", help="Read the unbound recipe definition")
    p.add_argument("name")
    p.add_argument("--revision", type=int)
    p.set_defaults(handler=lambda a: show_recipe(Store(), a.name, a.revision))
    p = sub.add_parser("recipe-history", help="List activations and rollbacks")
    p.add_argument("name")
    p.set_defaults(handler=lambda a: {"history": recipe_history(Store(), a.name)})
    p = sub.add_parser("recipe-rollback", help="Restore the previous tested definition")
    p.add_argument("name")
    p.add_argument("--expected", type=int)
    p.set_defaults(handler=lambda a: rollback_recipe(Store(), a.name, a.expected))
