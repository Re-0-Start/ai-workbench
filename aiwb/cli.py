"""UTF-8 command line and protocol launcher."""

import argparse, sys, os, traceback
from .base import ROOT, WorkError, VERSION, MAX_JSON, load, encode, read_json, safe_message
from .catalog import doctor, find, describe, discovery, products
from .engine import Runner
from .state import Store
from . import learning, planning
from .assist import access


class Parser(argparse.ArgumentParser):
    def __init__(self, *args, **kwargs):
        kwargs["allow_abbrev"] = False
        super().__init__(*args, **kwargs)

    def error(self, message):
        raise WorkError("usage", message)


def payload(p):
    g = p.add_mutually_exclusive_group()
    g.add_argument("--json", help="Inline JSON object")
    g.add_argument("--params", help="UTF-8 JSON parameter file")
    g.add_argument("--stdin", action="store_true", help="Read parameters from standard input")


def location(p, execution=True):
    p.add_argument("--workspace", "-w", default=".", help="Local project input directory")
    if execution:
        p.add_argument(
            "--compact",
            action="store_true",
            help="Return a short response and save the complete result alongside the receipt",
        )
        p.add_argument(
            "--strict", action="store_true", help="Do not automatically normalize numeric strings"
        )
        p.add_argument("--out-root", help="Parent directory for new output runs")
        p.add_argument("--online", action="store_true", help="Allow explicitly requested public queries")
        p.add_argument("--trusted", action="store_true", help="Allow tests of trusted local project code")


def params(a):
    if a.stdin:
        return load(sys.stdin.buffer.read(MAX_JSON + 1))
    if a.params:
        return read_json(a.params)
    return load(a.json) if a.json is not None else {}


def runner(a):
    grants = {k for k, v in [("network", a.online), ("trusted", a.trusted)] if v}
    return Runner(
        a.workspace,
        a.out_root,
        grants=grants,
        origin="mcp" if a.command == "mcp" else "cli",
        adaptive=not getattr(a, "strict", False),
    )


def parser():
    p = Parser(prog="wb", description="AI工作台 · Portable AI Workbench " + VERSION, allow_abbrev=False)
    p.add_argument("--pretty", action="store_true")
    sub = p.add_subparsers(dest="command")
    sub.add_parser("doctor", help="Check local tools and dependencies without network")
    q = sub.add_parser("find", help="Search capabilities in Chinese or English")
    q.add_argument("query", nargs="?", default="")
    q.add_argument("--limit", type=int, default=12)
    q = sub.add_parser("products", help="Map product names and aliases to working tools and known gaps")
    q.add_argument("query")
    q.add_argument("--limit", type=int, default=12)
    q.set_defaults(handler=lambda a: products(a.query, max(1, min(60, a.limit))))
    sub.add_parser("list", help="List all registered operations")
    q = sub.add_parser("describe", help="Get a schema, flags, and example")
    q.add_argument("op")
    q = sub.add_parser("run", help="Execute one typed operation")
    q.add_argument("op")
    payload(q)
    location(q)
    q = sub.add_parser("flow", help="Run a JSON workflow from file or -")
    q.add_argument("file")
    location(q)
    q = sub.add_parser("mcp", help="Start standard input/output MCP server")
    location(q)
    for cmd in ["allow", "revoke", "permissions"]:
        q = sub.add_parser(cmd, help="Manage per-machine, per-workspace consent")
        location(q, False)
        if cmd != "permissions":
            q.add_argument("scope", choices=("trusted", "network"))
    sub.add_parser("stats", help="Aggregate per-module outcomes and latency")
    q = sub.add_parser("learn", help="Persist a concise reusable lesson")
    q.add_argument("op")
    q.add_argument("lesson")
    q.add_argument("--evidence", default="")
    q.add_argument("--replaces", type=int)
    q = sub.add_parser("recall", help="Query prior lessons")
    q.add_argument("query", nargs="?", default="")
    q.add_argument("--all", action="store_true")
    q.add_argument("--limit", default=20, type=int)
    for name in (
        "review",
        "updates",
        "bundle",
        "recipes",
        "optimize",
        "assist",
        "local_session",
        "planning",
    ):
        if (ROOT / "aiwb" / (name + ".py")).is_file():
            import importlib

            importlib.import_module("aiwb." + name).register(sub)
    return p


def dispatch(a):
    policy = planning.command_policy(a.command)
    result = _dispatch(a)
    if result is not None and isinstance(result, dict):
        if a.command not in (
            "plan",
            "find",
            "list",
            "describe",
            "issues",
            "feedback-history",
            "usage",
            "recall",
            "recent",
            "stats",
            "efficiency",
            "insights",
        ) and not result.get("plan_file"):
            result.setdefault("quality_plan", policy)
        if getattr(a, "compact", False):
            return planning.compact(result)
    return result


def _dispatch(a):
    cmd = a.command
    if not cmd:
        if os.environ.get("AIWB_INTERACTIVE") == "1":
            from .local_session import terminal, session

            if terminal():
                return session()
        return {
            "name": "AI工作台",
            "version": VERSION,
            "operations": len(discovery()),
            "commands": [
                "find QUERY",
                "describe ID",
                "plan ID",
                "efficiency",
                "run ID --params FILE",
                "flow FILE",
                "mcp",
                "doctor",
                "recall QUERY",
                "trial",
                "issues",
                "insights",
                "recent",
                "feedback --help",
                "session",
                "--help",
            ],
        }
    if cmd == "doctor":
        return doctor()
    if cmd in ("find", "list"):
        return {"matches": find(a.query, max(1, min(500, a.limit))) if cmd == "find" else find("", 5000)}
    if cmd == "describe":
        store = Store()
        return {
            **describe(a.op),
            "experience": learning.experience(store, a.op),
            "quality_plan": planning.describe_plan(store, a.op),
        }
    if cmd == "run":
        return runner(a).run(a.op, params(a))
    if cmd == "flow":
        data = load(sys.stdin.buffer.read(MAX_JSON + 1)) if a.file == "-" else read_json(a.file)
        return runner(a).flow(data)
    if cmd == "mcp":
        from .mcp import serve

        serve(runner(a))
        return None
    if cmd in ("allow", "revoke", "permissions"):
        r = Runner(a.workspace)
        current = (
            sorted(r.allowed)
            if cmd == "permissions"
            else r.store.authorize(r.workspace, a.scope, cmd == "allow")
        )
        return {"workspace": str(r.workspace), **access(r), "grants": current}
    if cmd == "stats":
        return {"operations": Store().stats()}
    if cmd == "learn":
        return {"lesson": Store().learn(a.op, a.lesson, a.evidence, a.replaces)}
    if cmd == "recall":
        store = Store()
        return {
            "lessons": store.recall(a.query, a.all, a.limit),
            "experience": learning.experience(store, a.query)
            if a.query == "workbench" or a.query in discovery()
            else [],
        }
    return a.handler(a)


def main():
    a = None
    try:
        a = parser().parse_args()
        data = dispatch(a)
        if data is not None:
            print(encode({"ok": True, **data}, a.pretty))
        return 0
    except WorkError as e:
        print(encode(learning.boundary(e, op=getattr(a, "op", None)).data()))
    except (OSError, ValueError) as e:
        err = WorkError("invalid_request", safe_message(e))
        err.__cause__ = e
        print(encode(learning.boundary(err, op=getattr(a, "op", None)).data()))
    except Exception as e:
        if os.environ.get("AIWB_DEBUG") == "1":
            traceback.print_exc(file=sys.stderr)
        err = WorkError("internal_error", safe_message(e), kind=type(e).__name__)
        print(encode(learning.boundary(err, op=getattr(a, "op", None)).data()))
    return 2
