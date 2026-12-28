"""Foreground, local terminal entry point. No listeners, persistent broker or command forwarding."""

from __future__ import annotations
import os, sys, subprocess
from .base import ROOT, WorkError, encode, local_path, load, read_json
from .assist import access, trial, elevated
from .learning import feedback, boundary
from .state import Store
from .engine import Runner
from .learning import history, recent, insights, experience
from .catalog import find, describe, doctor


def terminal():
    return bool(sys.stdin and sys.stdout and sys.stdin.isatty() and sys.stdout.isatty())


def decide(platform, interactive, elevated, child):
    if not interactive:
        return "deny"
    return "request" if platform == "nt" and not elevated and not child else "inherit"


def console_workspace():
    for p in ROOT.parents:
        if (p / ".ai_workbench_root").is_file():
            return p / "项目 Projects" / "AI工作台作品"
    return ROOT / "工作台作品"


def install_ok():
    from .bundle import verify
    from pathlib import Path

    runtime = ROOT / "runtime/python.exe"
    if (
        not (ROOT / "release.json").is_file()
        or not runtime.is_file()
        or Path(sys.executable).resolve() != runtime.resolve()
    ):
        return False
    if any((ROOT / n).exists() for n in ("config.local.json", "engines", "portable_lib")):
        return False
    for folder in ("state", "runtime", "aiwb", "vendor", "packs", "resources"):
        if (ROOT / folder).resolve() != ROOT / folder:
            return False
    return verify(ROOT)["verified"]


def request_windows():
    """UAC request for the bundled, verified foreground entry only, with no arguments copied from caller."""
    import ctypes
    from ctypes import wintypes

    runtime = ROOT / "runtime/python.exe"
    if not install_ok():
        return False
    # Only the same file set is loaded by the foreground child. No elevated plugin, CLI or MCP arguments.
    if (ROOT / "config.local.json").exists() or (ROOT / "engines").exists():
        return False
    run = ctypes.WinDLL("shell32", use_last_error=True).ShellExecuteW
    run.argtypes = (
        wintypes.HWND,
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
        ctypes.c_int,
    )
    run.restype = ctypes.c_void_p
    args = subprocess.list2cmdline(["-I", "-B", str(ROOT / "wb.py"), "session", "--child"])
    return int(run(None, "runas", str(runtime), args, str(ROOT), 1) or 0) > 32


def interact(r, line):
    from . import planning

    key, _, tail = line.strip().partition(" ")
    planning.command_policy(key)
    tail = tail.strip()
    if key == "plan":
        name, _, text = tail.partition(" ")
        return planning.preview(r, op=name, params=load(text or "{}"))
    if key == "efficiency":
        return planning.summary(r.store, tail)
    if key == "permissions":
        return access(r)
    if key == "doctor":
        return doctor()
    if key == "find":
        return {"matches": find(tail, 10)}
    if key == "describe":
        return {
            **describe(tail),
            "experience": experience(r.store, tail),
            "quality_plan": planning.describe_plan(r.store, tail),
        }
    if key == "trial":
        return trial(r)
    if key == "recent":
        return {"runs": recent(r.store)}
    if key == "issues":
        return {"items": history(r.store, tail)}
    if key == "insights":
        return insights(r.store, tail)
    if key == "recall":
        return {"lessons": r.store.recall(tail), "experience": experience(r.store, tail) if tail else []}
    if key == "feedback-history":
        return {"items": history(r.store, rid=tail, feedback_only=True)}
    if key in ("feedback", "learn"):
        value = load(tail)
        if not isinstance(value, dict):
            raise WorkError("invalid_params", "请提供 JSON 对象。")
        if key == "learn":
            return {
                "lesson": r.store.learn(value.get("op"), value.get("lesson"), value.get("evidence", ""))
            }
        return {
            "feedback": feedback(
                r.store,
                value.get("run_id"),
                value.get("rating"),
                value.get("category"),
                value.get("reason", ""),
                value.get("step"),
                reviewer="human",
            )
        }
    if key == "run":
        name, _, text = tail.partition(" ")
        return r.run(name, load(text or "{}"))
    if key == "flow":
        return r.flow(read_json(local_path(tail, [r.workspace])))
    raise WorkError("usage", "请输入已登记的工作台命令。")


def session(child=False, standard=False):
    if not terminal():
        raise WorkError("interactive_required", "管理员请求只在本机前台交互终端中提供。")
    admin = elevated()
    if child and (os.name != "nt" or not admin):
        raise WorkError("permission_denied", "Windows 未授予管理员令牌。")
    if os.name == "nt" and admin and not install_ok():
        raise WorkError("integrity", "管理员会话需要完整且通过校验的本地版本。")
    workspace = console_workspace()
    if workspace.resolve() != workspace:
        raise WorkError("workspace", "工作目录已重定向。")
    action = decide(os.name, True, admin, child or standard)
    if action == "request":
        print("AI 工作台将向 Windows 请求本次前台会话的管理员权限。取消后将继续使用原有权限。", flush=True)
        if request_windows():
            return None
        print("未启用管理员会话。已取消、非完整安装或本地配置有变化时，保留原进程权限。")
    workspace.mkdir(parents=True, exist_ok=True)
    if workspace.resolve() != workspace:
        raise WorkError("workspace", "工作目录已重定向。")
    r = Runner(workspace, store=Store(ROOT / "state") if admin and os.name == "nt" else None, origin="cli")
    current = access(r)
    print("AI 工作台　" + ("管理员会话" if current["elevated"] else "当前用户会话"))
    print("项目目录　" + str(r.workspace))
    print(
        "trial 试用　find 关键词　describe 操作名　plan 操作名 JSON　run 操作名 JSON　flow 相对路径　efficiency　issues　recent　permissions　exit"
    )
    while True:
        try:
            line = input("AI工作台 > ").strip()
            if line.casefold() in ("exit", "quit", "退出"):
                return None
            if not line:
                continue
            print(encode(interact(r, line), True))
        except (KeyboardInterrupt, EOFError):
            return None
        except WorkError as e:
            print(encode(boundary(e, store=r.store).data(), True))


def register(sub):
    import argparse

    q = sub.add_parser(
        "session", help="Open the local interactive workbench. Windows may ask for UAC consent."
    )
    q.add_argument("--child", action="store_true", help=argparse.SUPPRESS)
    q.add_argument("--standard", action="store_true", help="Keep the existing process rights")
    q.set_defaults(handler=lambda a: session(a.child, a.standard))
