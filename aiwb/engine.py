"""Validated single operations and small typed pipelines."""

from __future__ import annotations
from contextlib import redirect_stdout
import copy, io, time, os, re, subprocess, sqlite3
from pathlib import Path
from .base import (
    ROOT,
    VERSION,
    WorkError,
    validate,
    input_schema,
    local_path,
    simple_name,
    DEFERRED,
    encode,
    clock,
    save,
    safe_message,
    suspicious,
)
from .catalog import entry, missing, scopes, tools
from .state import Store
from . import learning, planning, measurement
from .reuse import VerifiedFiles

REF = re.compile(r"^\$([a-zA-Z][a-zA-Z0-9_]{0,39})\.([a-zA-Z_][a-zA-Z0-9_]{0,80})$")
SAFE_STEP = re.compile(r"^[a-zA-Z][a-zA-Z0-9_]{0,39}$")


class Context:
    def __init__(self, workspace, output, previous=()):
        self.root = ROOT
        self.workspace = workspace
        self.output = output
        self._roots = [workspace, *previous]

    def file(self, value):
        return local_path(value, self._roots)

    def directory(self, value):
        return local_path(value, self._roots, "directory")

    def out(self, name):
        if not simple_name(name):
            raise WorkError("output_path", "仅允许输出目录中的普通文件名。")
        p = self.output / name
        if p.is_symlink() or p.resolve().parent != self.output:
            raise WorkError("output_path", "不允许写入链接。")
        return p

    def tool(self, name):
        if name not in tools():
            raise WorkError("missing_tool", f"未找到外部工具 {name}")
        return tools()[name]


def visit(value, on_ref):
    if isinstance(value, str):
        if value.startswith("$$"):
            return value[1:]
        if match := REF.fullmatch(value):
            return on_ref(*match.groups())
    if isinstance(value, dict):
        return {k: visit(v, on_ref) for k, v in value.items()}
    if isinstance(value, list):
        return [visit(v, on_ref) for v in value]
    return value


def effective(spec, params):
    if not isinstance(params, dict):
        raise WorkError("invalid_params", "参数必须是 JSON 对象。")
    defaults = {k: copy.deepcopy(s["default"]) for k, s in spec["inputs"].items() if "default" in s}
    return {**defaults, **copy.deepcopy(params)}


def _invalid_report(field):
    return WorkError("invalid_result", "测试报告中的字段与实际结果不一致。", field=field)


def _validate_test_report(op, result):
    counts = result.get("counts")
    categories = ("passed", "failed", "errors", "skipped")
    if not isinstance(counts, dict) or any(
        type(counts.get(k)) is not int or counts[k] < 0 for k in (*categories, "total")
    ):
        raise _invalid_report("counts")
    if counts["total"] != sum(counts[k] for k in categories):
        raise _invalid_report("counts.total")

    details = result.get("failures")
    num_failed = counts["failed"] + counts["errors"]
    if not isinstance(details, list) or len(details) != min(num_failed, 50):
        raise _invalid_report("failures")
    seen = {"failed": 0, "errors": 0}
    for row in details:
        status = row.get("status") if isinstance(row, dict) else None
        if status not in ("failed", "errors"):
            raise _invalid_report("failures.status")
        seen[status] += 1
    if any(n > counts[k] for k, n in seen.items()):
        raise _invalid_report("failures.status")

    findings = result.get("findings")
    if not isinstance(findings, list):
        raise _invalid_report("findings")
    levels = set()
    tagged = set()
    for finding in findings:
        if not isinstance(finding, dict):
            raise _invalid_report("findings")
        code, level = finding.get("code"), finding.get("level")
        if not isinstance(code, str) or not code or level not in ("fail", "review"):
            raise _invalid_report("findings")
        if code in ("test_failures", "runner_failed", "test_startup") and level != "fail":
            raise _invalid_report("findings.level")
        if code in ("no_tests", "incomplete") and level != "review":
            raise _invalid_report("findings.level")
        levels.add(level)
        tagged.add((code, level))

    if (("test_failures", "fail") in tagged) != bool(num_failed):
        raise _invalid_report("findings.test_failures")
    if (("no_tests", "review") in tagged) != (counts["total"] == counts["skipped"]):
        raise _invalid_report("findings.no_tests")
    if op == "appqa.flutter_test":
        code = result.get("exit_code")
        if type(code) is not int or (code != 0 and ("runner_failed", "fail") not in tagged):
            raise _invalid_report("exit_code")
    verdict = "fail" if "fail" in levels else "review" if levels else "pass"
    if result.get("verdict") != verdict:
        raise _invalid_report("verdict")


def validate_operation_result(op, result):
    """Check transportability for every operation and the shared test-report invariants."""
    if not isinstance(result, dict):
        raise WorkError("invalid_result", "模块结果必须是 JSON 对象。")
    try:
        encode(result).encode("utf-8")
    except (ValueError, TypeError, OverflowError, RecursionError):
        raise WorkError("invalid_result", "模块结果无法编码为 UTF-8 JSON。") from None
    if op in ("appqa.test_report", "appqa.flutter_test"):
        _validate_test_report(op, result)


def ensure_scope(spec, allowed, *, defer_dependencies=False):
    needed = sorted(set(scopes(spec)) - set(allowed))
    if needed:
        flags = ", ".join("--online" if n == "network" else "--trusted" for n in needed)
        raise WorkError(
            "consent_required",
            f"此操作需要授权 {flags}，也可用 allow 为本机该工作目录记录一次许可。",
            requires=needed,
        )
    if not defer_dependencies and (deps := missing(spec)):
        raise WorkError("missing_dependency", "未就绪的依赖项 " + ", ".join(deps), missing=deps)


def prepare(plan, allowed, *, single=False, ctx=None, defer_dependencies=False, cursor=None):
    if (
        not isinstance(plan, dict)
        or set(plan) - {"steps", "name", "version", "description"}
        or not isinstance(plan.get("steps"), list)
        or not 1 <= len(plan["steps"]) <= 64
    ):
        raise WorkError("invalid_flow", "工作流需有 1 至 64 个步骤。")
    previous = {}
    for i, step in enumerate(plan["steps"]):
        if cursor is not None:
            cursor.update(step=i + 1, op=step.get("op") if isinstance(step, dict) else None)
        if (
            not isinstance(step, dict)
            or set(step) - {"op", "params", "id"}
            or not isinstance(step.get("id"), str)
            or not SAFE_STEP.fullmatch(step["id"])
            or not isinstance(step.get("op"), str)
            or step["id"] in previous
        ):
            raise WorkError("invalid_flow", f"第 {i + 1} 步的 id 或 op 无效或重复。")
        spec, _ = entry(step["op"])
        ensure_scope(spec, allowed, defer_dependencies=defer_dependencies)
        p = effective(spec, step.get("params", {}))

        def check_ref(s, k):
            if s not in previous or k not in previous[s]["outputs"]:
                raise WorkError("invalid_flow", f"只能引用前面步骤已声明的输出 {s}.{k}")
            if spec.get("network"):
                raise WorkError("invalid_flow", "联网检索只接受明确指定的查询，不可自动发送上一步的内容。")
            return DEFERRED

        concrete = p if single else visit(p, check_ref)
        validate(concrete, input_schema(spec), ctx=ctx)
        if not single:
            planning.check_links(p, spec["inputs"])
        planning.prerequisite(step["op"], concrete)
        if spec.get("network") and suspicious(concrete.get("query", "")):
            raise WorkError("invalid_query", "公开检索词中可能包含凭据，已在请求前停止。")
        previous[step["id"]] = spec
    return plan


class Runner:
    def __init__(
        self, workspace=None, out_root=None, store=None, grants=(), origin="python", adaptive=True
    ):
        raw = os.fspath(workspace or Path.cwd())
        if raw.startswith(("//", "\\\\")):
            raise WorkError("workspace", "请选择本机工作目录。")
        self.workspace = Path(raw).resolve()
        if not self.workspace.is_dir() or not self.workspace.name:
            raise WorkError("workspace", "请选择现有项目目录，避免直接使用整个磁盘。")
        self.store = store or Store()
        self.origin = origin
        self.adaptive = adaptive
        self.launch_grants = frozenset(grants)
        if out_root:
            if os.fspath(out_root).startswith(("//", "\\\\")):
                raise WorkError("output_path", "输出根目录必须是本地路径。")
            self.out_root = Path(out_root).resolve()
        else:
            folder = self.workspace / "AIWB-output"
            if folder.is_symlink() or folder.resolve().parent != self.workspace:
                raise WorkError("output_path", "默认输出目录不得跨越工作区。")
            self.out_root = folder.resolve()

    @property
    def allowed(self):
        grants = self.store.grants(self.workspace)
        if os.name == "nt" and "trusted" in grants:
            from .assist import elevated

            if elevated():
                grants.discard("trusted")
        return grants | self.launch_grants

    def run(self, op, params):
        receipt = self.flow({"steps": [{"id": "result", "op": op, "params": params}]}, single=True)
        return {**{k: v for k, v in receipt.items() if k != "steps"}, **receipt["steps"][0]}

    def flow(self, plan, single=False):
        cursor = {"op": None, "step": 0, "phase": "preflight"}
        stamp = clock()
        rid = learning.run_id()
        try:
            return self._execute(plan, single, cursor, stamp, rid)
        except Exception as exc:
            if isinstance(exc, WorkError) and "diagnosis" in exc.context:
                raise
            failed = learning.failure(
                self.store,
                exc,
                cursor["op"],
                phase=cursor["phase"],
                step=cursor["step"],
                rid=rid,
                origin=self.origin,
            )
            failed.context["planning"] = {
                "state": "blocked",
                "priority": list(planning.PRIORITY),
                "action": failed.context["diagnosis"]["advice"],
            }
            raise failed from None

    def _execute(self, plan, single, cursor, stamp, run_id):
        began = time.perf_counter()
        fixes = {}
        if (
            self.adaptive
            and isinstance(plan, dict)
            and isinstance(plan.get("steps"), list)
            and len(plan["steps"]) <= 64
        ):
            # Normalize only literal, losslessly representable inputs. Never edit callers' dictionaries.
            plan = {**plan, "steps": list(plan["steps"])}
            for i, step in enumerate(plan["steps"]):
                if not isinstance(step, dict) or not isinstance(step.get("op"), str):
                    continue
                cursor.update(step=i + 1, op=step["op"])
                fixed, fields = learning.numeric_fix(step["op"], step.get("params", {}))
                if fields:
                    plan["steps"][i] = {**step, "params": fixed}
                    fixes[i] = fields
            cursor.update(step=0, op=None)
        if "network" in self.launch_grants:
            prepare(
                plan,
                self.allowed,
                single=single,
                ctx=Context(self.workspace, self.out_root),
                defer_dependencies=True,
                cursor=cursor,
            )
            resolving = False
        # An explicit online launch can recover a missing, pinned module. Never fetch random code.
        if (
            "network" in self.launch_grants
            and isinstance(plan, dict)
            and isinstance(plan.get("steps"), list)
        ):
            steps = plan["steps"]
            if len(steps) <= 64:
                for n, step in enumerate(steps, 1):
                    if isinstance(step, dict) and isinstance(step.get("op"), str):
                        cursor.update(step=n, op=step["op"], phase="restore")
                        spec, _ = entry(step["op"])
                        if missing(spec) and set(scopes(spec)) <= self.allowed:
                            if not resolving:
                                # Forecast before an actual repair. Refresh after the environment has changed.
                                planning.forecast(self, steps, single=single)
                                resolving = True
                            from .updates import restore

                            restore(step["op"], self.store, online=True)
        cursor.update(step=0, op=None, phase="preflight")
        prepare(
            plan, self.allowed, single=single, ctx=Context(self.workspace, self.out_root), cursor=cursor
        )
        projection = planning.forecast(self, plan["steps"], single=single)
        for i, fields in fixes.items():
            projection["steps"][i]["normalize_fields"] = fields
        matches = VerifiedFiles(projection, self.adaptive)
        cursor.update(step=0, op=None, phase="output")
        folder = self.out_root / run_id
        folder.mkdir(parents=True, exist_ok=False)
        folder = folder.resolve()
        receipt = folder / "receipt.json"
        plan_file = folder / "quality-plan.json"
        save(plan_file, projection)
        used = 0
        reused_count = 0
        actual_ops = set()

        def resources():
            return {
                "steps": len(summary["steps"]),
                "module_calls": used,
                "tools": len(actual_ops),
                "reused": reused_count,
                "elapsed_ms": round((time.perf_counter() - began) * 1000, 2),
                "host_tokens": None,
            }

        summary = {
            "ok": False,
            "version": VERSION,
            "run_id": run_id,
            "at": stamp,
            "plan_file": plan_file.name,
            "planning": planning.small(projection),
            "diagnostics_saved": callable(getattr(type(self.store), "connection", None)),
            "steps": [],
        }
        results = {}
        steps = []
        previous = []
        for index, step in enumerate(plan["steps"]):
            sid, op = step["id"], step["op"]
            cursor.update(step=index + 1, op=op, phase="execution")
            spec, mod = entry(op)
            try:
                hints = learning.experience(self.store, op, 3)
            except (sqlite3.Error, OSError, WorkError):
                hints = []
                summary["diagnostics_saved"] = False
            out = folder / f"{index + 1:02d}-{sid}"
            out.mkdir()
            ctx = Context(self.workspace, out, previous)
            ctx.store = self.store

            def replace_ref(a, b):
                if b not in results[a]:
                    raise WorkError("missing_result", f"步骤 {a} 未生成可选结果 {b}")
                return copy.deepcopy(results[a][b])

            start = time.perf_counter()
            build = projection["steps"][index]["build"]
            p = {}
            result = None
            failure = None
            cause = None
            reused_from = None
            signature = None
            invoked = False
            try:
                if scopes(spec):
                    ensure_scope(spec, self.allowed)
                params = step.get("params", {})
                p = effective(spec, params if single else visit(params, replace_ref))
                validate(p, input_schema(spec), ctx=ctx)
                signature = matches.match(index + 1, op, p, ctx, build)
                result, reused_from = matches.reuse(signature, index + 1, ctx)
                if reused_from is None:
                    invoked = True
                    actual_ops.add(op)
                    used += 1
                    with redirect_stdout(io.StringIO()):
                        result = mod.run(op, p, ctx)
                else:
                    reused_count += 1
                validate_operation_result(op, result)
            except WorkError as e:
                failure = e
                cause = e
            except Exception as e:
                cause = e
                if isinstance(e, subprocess.TimeoutExpired):
                    failure = WorkError("timeout", "模块执行时间超过限制。")
                else:
                    failure = WorkError("operation_failed", safe_message(e), kind=type(e).__name__)
            ms = round((time.perf_counter() - start) * 1000)
            status = failure.code if failure else "ok"
            summary["steps"].append({"id": sid, "op": op, "build": build, "ms": ms, "status": status})
            if failure:
                if not measurement.log_step(
                    self.store,
                    run_id,
                    index + 1,
                    op,
                    build,
                    "failed" if invoked else "not_run",
                    ms,
                    False,
                    status,
                    p,
                ):
                    summary["diagnostics_saved"] = False
                learning.failure(
                    self.store,
                    failure,
                    op,
                    rid=run_id,
                    step=index + 1,
                    phase="execution",
                    origin=self.origin,
                    build=build,
                    cause=cause,
                )
                summary["steps"][-1]["diagnosis"] = failure.context.get("diagnosis")
                summary["resources"] = resources()
                failure.context.update(
                    plan_file=str(plan_file), planning=summary["planning"], resources=summary["resources"]
                )
                if not summary["diagnostics_saved"] or failure.context.get("diagnostics_saved") is False:
                    summary["diagnostics_saved"] = False
                    failure.context["diagnostics_saved"] = False
                save(receipt, summary)
                failure.context.update(step=sid, operation=op, receipt=str(receipt))
                raise failure
            try:
                quality = learning.check_quality(
                    self.store, run_id, index + 1, op, result, self.origin, build
                )
            except (sqlite3.Error, OSError):
                available = learning.assess(op, result)
                quality = {"signals": available, "status": learning.level(available)}
                summary["diagnostics_saved"] = False
            improvements = []
            if index in fixes:
                try:
                    improvements.append(
                        learning.repaired(
                            self.store,
                            run_id,
                            index + 1,
                            op,
                            "numeric_type",
                            self.origin,
                            build,
                            fixes[index],
                        )
                    )
                except (sqlite3.Error, OSError):
                    summary["diagnostics_saved"] = False
                    improvements.append({"code": "numeric_type", "fields": fixes[index]})
            matches.retain(signature, index + 1, ctx, result, quality)
            evidence = measurement.evidence(op, result, quality)
            if not measurement.log_step(
                self.store, run_id, index + 1, op, build, evidence, ms, reused_from is not None, status, p
            ):
                summary["diagnostics_saved"] = False
            summary["steps"][-1].update(
                quality=quality, improvements=improvements, evidence=evidence, reused_from=reused_from
            )
            results[sid] = result
            previous.append(out)
            steps.append(
                {
                    "id": sid,
                    "op": op,
                    "ms": ms,
                    "result": result,
                    "reused_from": reused_from,
                    "evidence": evidence,
                    "quality": quality,
                    "improvements": improvements,
                    "experience": hints,
                }
            )
        signals = [{**item, "step": n} for n, s in enumerate(steps, 1) for item in s["quality"]["signals"]]
        summary["ok"] = True
        summary["quality_status"] = learning.level(signals)
        summary["resources"] = resources()
        if summary["quality_status"] not in ("fail", "warn"):
            if not measurement.log_time(
                self.store,
                run_id,
                measurement.pattern(plan["steps"], projection["steps"]),
                summary["resources"]["elapsed_ms"],
            ):
                summary["diagnostics_saved"] = False
        cursor.update(phase="output")
        save(receipt, summary)
        return {
            "ok": True,
            "run_id": run_id,
            "receipt": str(receipt),
            "output": str(folder),
            "planning": summary["planning"],
            "plan_file": str(plan_file),
            "resources": summary["resources"],
            "quality_status": summary["quality_status"],
            "quality_findings": len(signals),
            "diagnostics_saved": summary["diagnostics_saved"],
            "improvement_count": sum(len(s["improvements"]) for s in steps),
            "steps": steps,
        }
