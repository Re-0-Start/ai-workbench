"""A local quality forecast and actionable plan, before engine dispatch. No model calls or source requests."""

from __future__ import annotations
from pathlib import Path
import time
from .base import (
    WorkError,
    clock,
    hashfile,
    validate,
    input_schema,
    read_json,
    encode,
    DEFERRED,
    suspicious,
)
from .policy import PRIORITY, RULE, brief, select, KINDS
from .catalog import entry, missing, scopes
from .criteria import criteria
from .diagnosis import diagnose
from .measurement import History, summary, report_usage
from . import reuse, measurement

COST_RULE = "只有同等质量的可交付方案才比较成本。无法读取的额度保持未知。"
SAFE_STATE = {
    "blocked": "缺少前提，先处理阻碍。",
    "review": "存在需核对的条件或历史信号，请针对性检查。",
    "human_review": "可制作候选，主观效果需人确认。",
    "supported": "同版本有实测依据，仍需验收本次成品。",
    "unverified": "具备执行条件，实际质量待验证。",
    "pending_inputs": "实际输入尚未齐备。",
}


def check_conditions(op, spec, params, history, allowed=None, build="", blockers=()):
    contract = criteria(op, spec, params)
    pending = sorted(set(scopes(spec)) - set(allowed or ())) if allowed is not None else []
    deps = missing(spec)
    issues = list(blockers)
    if pending:
        issues.append("consent_required")
    if deps:
        issues.append("missing_dependency")
    if issues:
        state = "blocked"
    elif (
        history["failed"]
        or history["review"]
        or history["low_feedback"]
        or history["issues"]
        or contract["risks"]
    ):
        state = "review"
    elif contract["human"]:
        state = "human_review"
    elif history["checked"] >= 3:
        state = "supported"
    else:
        state = "unverified"
    return {
        "op": op,
        **contract,
        "forecast": state,
        "expectation": SAFE_STATE[state],
        "history": history,
        "build": build,
        "scopes": scopes(spec),
        "missing": deps,
        "pending": pending,
        "blockers": sorted(set(issues)),
    }


def describe_plan(store, op):
    spec, mod = entry(op)
    build = hashfile(mod.__file__)[:16]
    with History(store) as history:
        row = check_conditions(op, spec, {}, history.for_op(op, build), build=build)
    return {
        "priority": list(PRIORITY),
        "stage": "operation_only",
        "requires_actual_input_check": True,
        **row,
    }


def prerequisite(op, params):
    if op in ("qr.segno", "qr.qrcode") and all(
        type(params.get(k)) is str for k in ("error", "text", "light", "dark")
    ):
        from packs.textdata import validate_qr

        try:
            validate_qr(params)
        except ImportError:
            return  # A missing dependency is reported independently.
        except (ValueError, KeyError, UnicodeError):
            raise WorkError(
                "invalid_params",
                "二维码容量或前景背景对比不符合要求。按纠错级别检查 UTF-8 字节长度，灰度差至少 110。",
            ) from None


def check_links(values, inputs):
    from .engine import REF

    # Reject known incompatible references. Undeclared output types stay deferred until a real value exists.
    def visit(value, schema):
        if isinstance(value, str):
            ref = REF.fullmatch(value)
            if not ref:
                return False
            if schema.get("format") in ("file", "directory") and ref.group(2) in {
                "matched",
                "passed",
                "verified",
                "valid",
                "has_audio",
                "shortest_steps",
                "count",
                "solvable",
                "connected",
                "width",
                "height",
                "frame_count",
                "duration_ms",
                "duration_s",
                "issue_count",
            }:
                raise WorkError(
                    "invalid_flow", "文件参数引用了已知的数值或布尔字段，请选择上游产物的文件路径。"
                )
            return True
        if isinstance(value, dict):
            return any([visit(v, schema.get("properties", {}).get(k, {})) for k, v in value.items()])
        if isinstance(value, list):
            return any([visit(v, schema.get("items", {})) for v in value])
        return False

    return visit(values, {"properties": inputs})


def _recommend(records):
    tips = []
    if len(records) > 1:
        tips.append("一次提交流程，直接传递输出引用，保留各项检查。")
    if any(r.get("reuse_candidate") for r in records):
        tips.append("同一轮中仅复用参数和内容均验证相同的确定性结果，失败时重新执行。")
    if any(r["human"] for r in records):
        tips.append("成品观感需人工判断，不能用耗时或调用成功代替认可。")
    if any(r["scopes"] for r in records):
        tips.append("不缓存联网结果，不合并授权操作。")
    ids = {r["op"] for r in records}
    if "video.export" in ids and ids.intersection({"video.grade", "video.trim", "video.reframe"}):
        tips.append(
            "若不需要单独中间片段，可在 video.export 一次完成裁切、改幅与调色，核对时码和色彩后再采用。"
        )
    if "speech.dub" in ids:
        tips.append("配音前先核对时段与语速，合成后再对照音画时长。")
    if "game.level_generate" in ids and "game.level_check" not in ids:
        tips.append("需要保证能通关时，将关卡交给 game.level_check 求解并回放。")
    if not tips:
        tips.append("复用已验证的原件和方法，重新核对此次交付。")
    return tips[:6]


def forecast(runner, steps, *, single=False, validate_inputs=False, parallel=False, allow_reuse=True):
    """No parameter values or user step labels leave this process in planning/telemetry data."""
    from .engine import effective, visit, Context, SAFE_STEP
    from .learning import numeric_fix

    if not isinstance(steps, list) or not 1 <= len(steps) <= 64:
        raise WorkError("invalid_flow", "计划需要 1 到 64 个登记步骤。")
    started = time.perf_counter()
    output = []
    seen = {}
    refmap = {}
    allowed = runner.allowed
    hashes = {}
    timings = []
    with History(runner.store) as history:
        for n, st in enumerate(steps, 1):
            if (
                not isinstance(st, dict)
                or set(st) - {"id", "op", "params"}
                or not isinstance(st.get("op"), str)
            ):
                raise WorkError("invalid_flow", "步骤结构无效。")
            op = st["op"]
            spec, mod = entry(op)
            if mod.__file__ not in hashes:
                hashes[mod.__file__] = hashfile(mod.__file__)[:16]
            build = hashes[mod.__file__]
            sample = history.for_op(op, build)
            fields = []
            literal = st.get("params", {})
            if runner.adaptive and validate_inputs:
                literal, fields = numeric_fix(op, literal)
            raw = effective(spec, literal)
            blocked = []
            deferred = False
            if validate_inputs:
                step_id = st.get("id")
                if not isinstance(step_id, str) or not SAFE_STEP.fullmatch(step_id) or step_id in refmap:
                    raise WorkError("invalid_flow", "步骤编号不合法或重复。")

                def placeholder(prev, k):
                    if prev not in refmap or k not in refmap[prev] or spec.get("network"):
                        raise WorkError("invalid_flow", "步骤引用不符合约定。")
                    return DEFERRED

                try:
                    data = raw if single else visit(raw, placeholder)
                    validate(data, input_schema(spec), ctx=Context(runner.workspace, runner.out_root))
                    if not single:
                        deferred = check_links(raw, spec["inputs"])
                    prerequisite(op, data)
                    if spec.get("network") and suspicious(data.get("query", "")):
                        raise WorkError("invalid_query", "检索词可能包含凭据。")
                except WorkError as e:
                    blocked.append(diagnose(op, e)["code"])
                refmap[step_id] = spec["outputs"]
            elif not single:
                deferred = check_links(raw, spec["inputs"])
            row = check_conditions(op, spec, raw, sample, allowed, build, blocked)
            row["step"] = n
            row["pending_inputs"] = deferred
            if deferred and row["forecast"] in ("unverified", "supported"):
                row["forecast"] = "pending_inputs"
                row["expectation"] = SAFE_STATE["pending_inputs"]
            if fields:
                row["normalize_fields"] = fields
            operations_key = (
                reuse.key(op, raw)
                if runner.adaptive and allow_reuse and not row["blockers"] and not row["scopes"]
                else None
            )
            if operations_key:
                if operations_key in seen:
                    row["reuse_candidate"] = seen[operations_key]
                else:
                    seen[operations_key] = n
            timings.append(sample["median_ms"])
            output.append(row)
        signature = measurement.pattern(steps, output)
        end_to_end, samples, reported = history.time_for(signature)
    blocked = any(i["blockers"] for i in output)
    unknown = any(t is None for t in timings)
    estimate = None if unknown or blocked else (max(timings) if parallel else sum(timings))
    here = {
        "steps": len(output),
        "tools": len({r["op"] for r in output}),
        "network_steps": sum("network" in r["scopes"] for r in output),
        "possible_reuse": sum("reuse_candidate" in r for r in output),
        "elapsed_ms": end_to_end if not blocked and not parallel else None,
        "module_ms": estimate,
        "timed_steps": sum(t is not None for t in timings),
        "workflow_samples": samples if not parallel else 0,
        "host_tokens": None,
        "median_reported_tokens": reported if not parallel else None,
        "quota": None,
        "basis": "local_workflow_median"
        if end_to_end is not None and not blocked and not parallel
        else "insufficient_workflow_data",
    }
    risk = (
        "blocked"
        if blocked
        else next(
            (
                k
                for k in ["review", "pending_inputs", "human_review", "unverified"]
                if any(q["forecast"] == k for q in output)
            ),
            "supported",
        )
    )
    return {
        "priority": list(PRIORITY),
        "created_at": clock(),
        "scope": "before_dispatch",
        "ready": not blocked,
        "executed": False,
        "state": risk,
        "forecast": SAFE_STATE[risk],
        "steps": output,
        "cost": here,
        "strategy": _recommend(output),
        "rule": RULE,
        "estimator_ms": round((time.perf_counter() - started) * 1000, 3),
    }


def preview(
    runner,
    *,
    op=None,
    params=None,
    steps=None,
    family=None,
    recipe=None,
    candidates=None,
    minimum_quality=0,
    kind=None,
    query=None,
):
    choices = sum(v is not None for v in (op, steps, family, recipe, kind, query))
    if choices > 1 or not choices and candidates is None:
        raise WorkError("invalid_params", "请提供一个操作、工作流、配方、比较组，或同目标候选表。")
    if params is not None and not isinstance(params, dict):
        raise WorkError("invalid_params", "参数必须为对象。")
    if steps is not None and params is not None:
        raise WorkError("invalid_params", "流程的参数写入各步骤。")
    if candidates is None and minimum_quality != 0:
        raise WorkError("invalid_params", "数值质量下限只适用于同一量表下的候选。")
    if not choices and params is not None:
        raise WorkError("invalid_params", "候选比较不接收额外的操作输入。")
    data = {"priority": list(PRIORITY), "executed": False, "rule": RULE}
    if query is not None:
        from .catalog import find

        if (
            not isinstance(query, str)
            or not 1 <= len(query.strip()) <= 512
            or params is not None
            or suspicious(query)
        ):
            raise WorkError("invalid_query", "请提供不含私密信息的目标关键词。")
        matches = []
        allowed = runner.allowed
        with History(runner.store) as history:
            hashes = {}
            for item in find(query, 5):
                key = item["id"]
                spec, mod = entry(key)
                if mod.__file__ not in hashes:
                    hashes[mod.__file__] = hashfile(mod.__file__)[:16]
                build = hashes[mod.__file__]
                h = history.for_op(key, build)
                row = check_conditions(key, spec, {}, h, allowed, build)
                match = {
                    k: row[k] for k in ("op", "forecast", "target", "improve", "check", "human", "blockers")
                }
                match.update(required=spec["required"], module_ms=h["median_ms"])
                matches.append(match)
        data.update(
            matches=matches,
            stage="discovery",
            note="只按任务相关性缩小范围，未校验实际输入。不同交付物不能直接比价。",
        )
    if kind is not None:
        if kind not in KINDS or params is not None:
            raise WorkError("invalid_params", "请指定已知任务类别。")
        data["quality_plan"] = brief(kind)
    if recipe is not None:
        from .recipes import bind_steps, show_recipe

        doc = show_recipe(runner.store, recipe)["definition"]
        steps = bind_steps(doc, params or {})
        if doc.get("checks"):
            data["mandatory_checks"] = len(doc["checks"])
    if family is not None:
        from .review import group

        members = group(family)["members"]
        alternatives = [
            {"id": f"candidate{i}", "op": name, "params": params or {}} for i, name in enumerate(members)
        ]
        data.update(
            forecast(
                runner, alternatives, single=True, validate_inputs=True, parallel=True, allow_reuse=False
            )
        )
        data["estimate_scope"] = "parallel_comparison"
        usable = {s["op"] for s in data["steps"] if not s["blockers"]}
        data["selection"] = {"op": None, "source": "blocked", "basis": "constraints"}
        if usable:
            from .review import resolve_route

            suggested = resolve_route(runner, family)["decision"]
            if suggested["op"] in usable:
                data["selection"] = suggested
    elif op is not None or steps is not None:
        single = op is not None
        if single:
            steps = [{"id": "result", "op": op, "params": params or {}}]
        data.update(forecast(runner, steps, single=single, validate_inputs=True))
    if candidates is not None:
        try:
            data["comparison"] = select(candidates, minimum_quality)
        except ValueError as e:
            raise WorkError("invalid_params", str(e)) from None
        data["ready"] = data.get("ready", True) and data["comparison"]["selected"] is not None
        if data["comparison"]["selected"] is None:
            data["next"] = "先补齐可比证据或提高质量，保留等价候选，不能为节省成本自行降低要求。"
    return data


def family_choice(runner, name):
    """Latency only breaks valid, current ties with interchangeable output contracts."""
    from .review import preferred, group, fingerprint

    default, why = preferred(runner.store, name)
    decision = {"op": default, "source": why, "basis": "quality_evidence"}
    if why != "human" or name not in ("resize", "qr") or not runner.adaptive:
        return decision
    rec = runner.store.choices(name, 1)[0]
    winners = rec["winners"]
    if len(winners) < 2:
        return decision
    score = []
    allowed = runner.allowed
    for op in winners:
        if op not in group(name)["members"]:
            return decision
        spec, mod = entry(op)
        if (
            missing(spec)
            or set(scopes(spec)) - allowed
            or rec["scores"].get("fingerprints", {}).get(op) != fingerprint(op)
        ):
            return decision
        with History(runner.store) as hist:
            h = hist.for_op(op, hashfile(mod.__file__)[:16])
        if (
            h["samples"] < 3
            or h["review"]
            or h["failed"]
            or h["low_feedback"]
            or h["issues"]
            or h["median_ms"] is None
        ):
            return decision
        if name == "qr" and h["checked"] < 3:
            return decision
        # Both use one local operation with equal host interface. No usage is inferred from execution time.
        score.append(
            {
                "id": op.replace(".", "_"),
                "quality": 100,
                "meets": True,
                "quota": h.get("median_reported_tokens") if h.get("reported_samples", 0) >= 3 else None,
                "elapsed_ms": h["median_ms"],
                "tools": 1,
                "complexity": 1,
            }
        )
    ranking = select(score)
    winner = next((i for i in winners if i.replace(".", "_") == ranking["selected"]), None)
    if winner and winner != default:
        return {"op": winner, "source": "human", "basis": ranking["basis"], "tied": True}
    return decision


def small(plan):
    focus = plan["steps"][-1]
    return {
        "state": plan["state"],
        "target": focus["target"],
        "improve": focus["improve"],
        "check": focus["check"],
        "tools": plan["cost"]["tools"],
        "expected_ms": plan["cost"]["elapsed_ms"],
        "possible_reuse": plan["cost"]["possible_reuse"],
        "human_review": any(i["human"] for i in plan["steps"]),
    }


def command_policy(command):
    if command in ("update-check", "restore", "acquire", "bundle"):
        kind = "setup"
    elif command in ("trial", "verify", "doctor", "permissions", "status", "optimize", "feedback", "usage"):
        kind = "validation"
    elif command in ("compare", "best", "choose", "rollback", "choices"):
        kind = "review"
    elif command in ("flow", "run", "recipe-run", "recipe_run", "recipe-save", "recipe-try"):
        kind = "workflow"
    elif command in (
        "find",
        "describe",
        "plan",
        "insights",
        "efficiency",
        "list",
        "products",
        "candidates",
    ):
        kind = "planning"
    else:
        kind = "general"
    return brief(kind, 1, 1)


def compact(data):
    """Reduce tool chatter without removing material from the full local result or dropping quality issues."""
    if not isinstance(data, dict) or not data.get("ok") or not data.get("output") or not data.get("run_id"):
        return data
    folder = Path(data["output"])
    if not folder.is_dir():
        return data
    full = encode(data)
    cover = {
        k: data[k]
        for k in (
            "ok",
            "run_id",
            "receipt",
            "plan_file",
            "quality_status",
            "quality_findings",
            "diagnostics_saved",
            "selection",
            "family",
            "improvement_count",
            "resources",
        )
        if k in data
    }
    rows = data.get("steps") or [data]
    if not all(isinstance(row, dict) for row in rows):
        return data
    codes = []
    for row in rows:
        for item in row.get("quality", {}).get("signals", []):
            if item["code"] not in codes:
                codes.append(item["code"])
    cover.update(compact=True, signals=codes, steps=len(rows))
    target = folder / "full-result.json"
    cover["result_file"] = str(target)
    cover["full_bytes"] = len(full.encode("utf-8"))
    if len(encode(cover).encode("utf8")) >= cover["full_bytes"]:
        return data
    from .base import atomic

    atomic(target, full)
    return cover


def register(sub):
    from .cli import payload, location, runner, params
    from .state import Store

    p = sub.add_parser("plan", help="Predict feasibility, checks and effort without running any module")
    p.add_argument("op", nargs="?")
    p.add_argument("--flow")
    p.add_argument("--query", help="One local query for matching operations and their quality conditions")
    p.add_argument(
        "--kind", choices=KINDS, help="General policy for a host action or an external application"
    )
    p.add_argument("--family")
    p.add_argument("--recipe")
    p.add_argument(
        "--candidates", help="Local JSON array of comparable offers, with matching quality scale"
    )
    p.add_argument("--minimum-quality", type=float, default=0)
    payload(p)
    location(p)

    def handle(a):
        spec = {}
        if a.flow:
            doc = read_json(a.flow)
            if (
                not isinstance(doc, dict)
                or set(doc) - {"steps", "name", "version", "description"}
                or "steps" not in doc
            ):
                raise WorkError("invalid_flow", "请输入有效流程。")
            spec["steps"] = doc["steps"]
        if a.candidates:
            spec["candidates"] = read_json(a.candidates)
        if a.params or a.stdin or a.json is not None:
            spec["params"] = params(a)
        return preview(
            runner(a),
            op=a.op,
            family=a.family,
            recipe=a.recipe,
            kind=a.kind,
            query=a.query,
            minimum_quality=a.minimum_quality,
            **spec,
        )

    p.set_defaults(handler=handle)
    p = sub.add_parser(
        "usage", help="Record the actual total token count reported by the client for a single run"
    )
    p.add_argument("run_id")
    p.add_argument("--host-tokens", required=True, type=int)
    p.set_defaults(handler=lambda a: {"reported": report_usage(Store(), a.run_id, a.host_tokens)})
    p = sub.add_parser("efficiency", help="Real work, reuse and optional user-reported token counts")
    p.add_argument("op", nargs="?")
    p.set_defaults(handler=lambda a: summary(Store(), a.op))
