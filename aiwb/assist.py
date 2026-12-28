"""Local trial, run feedback and workspace permission information."""

from __future__ import annotations
import os
from pathlib import Path
from . import learning
from .base import WorkError, VERSION, hashfile, save
from .catalog import entry, missing
from .engine import Runner
from .state import Store


def elevated():
    admin = None
    if os.name == "nt":
        import ctypes

        try:
            admin = bool(ctypes.windll.shell32.IsUserAnAdmin())
        except (OSError, AttributeError):
            pass
    elif hasattr(os, "geteuid"):
        admin = os.geteuid() == 0
    return admin


def access(runner):
    return {
        "elevated": elevated(),
        "os_access": "inherited",
        "persistent_admin": False,
        "grants": sorted(runner.allowed),
        "project_grants": sorted(runner.store.grants(runner.workspace)),
        "launch_grants": sorted(runner.launch_grants),
        "all_workbench_scopes": {"network", "trusted"} <= runner.allowed,
        "scope_binding": "machine_account_workspace",
        "allow_arbitrary_shell": False,
    }


def trial(r):
    have_art = all(not missing(entry(name)[0]) for name in ("flower.paint", "visual.resize"))
    plan = []
    if have_art:
        plan.extend(
            [
                {"id": "art", "op": "flower.paint", "params": {"size": 512, "seed": 42, "petals": 8}},
                {
                    "id": "thumb",
                    "op": "visual.resize",
                    "params": {"src": "$art.image", "width": 192, "height": 192},
                },
            ]
        )
    plan.extend(
        [
            {
                "id": "level",
                "op": "game.level_generate",
                "params": {"width": 13, "height": 9, "beacons": 2, "seed": 621},
            },
            {"id": "solve", "op": "game.level_check", "params": {"level": "$level.level"}},
            {
                "id": "replay",
                "op": "game.level_check",
                "params": {"level": "$level.level", "moves": "$solve.solution"},
            },
        ]
    )
    if missing(entry("game.level_generate")[0]):
        plan = []
    # Independent known-answer check even in the portable Python-only build.
    artifact = r.out_root / ("selftest-" + learning.run_id()) / "fixture.txt"
    artifact.parent.mkdir(parents=True, exist_ok=False)
    with artifact.open("xb") as f:
        f.write(b"abc")
    plan.append(
        {
            "id": "verify",
            "op": "defense.checksum",
            "params": {
                "src": str(artifact),
                "expected": "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
            },
        }
    )
    scoped = Runner(artifact.parent, r.out_root, r.store, origin=r.origin)
    report = scoped.flow({"steps": plan})
    try:
        return _verify(r, report, artifact)
    except Exception as exc:
        if isinstance(exc, WorkError) and exc.context.get("diagnosis"):
            raise
        raise learning.failure(
            r.store, exc, "workbench", rid=report["run_id"], phase="trial_check", origin=r.origin
        ) from None


def _verify(r, report, artifact):
    byid = {s["id"]: s["result"] for s in report["steps"]}
    checks = {}
    if "verify" in byid:
        checks["digest_matches"] = byid["verify"]["matched"] is True
    if "solve" in byid:
        checks.update(
            reachable=byid["solve"]["solvable"] is True,
            playback_won=byid["replay"]["simulation"]["state"] == "won",
        )
        artifact = Path(byid["level"]["preview"])
    if "art" in byid:
        from PIL import Image

        artifact = Path(byid["art"]["image"])
        for key, filename, size in [("image", artifact, 512), ("thumbnail", byid["thumb"]["image"], 192)]:
            with Image.open(filename) as im:
                im.load()
                checks[key] = im.size == (size, size) and im.format == "PNG" and bool(im.getbbox())
    checks["no_failed_quality_check"] = report["quality_status"] != "fail"
    verified = all(v is True for v in checks.values())
    result = {
        "run_id": report["run_id"],
        "version": VERSION,
        "verified": verified,
        "diagnostics_saved": report.get("diagnostics_saved", True),
        "origin": r.origin,
        "steps": [s["op"] for s in report["steps"]],
        "checks": checks,
        "quality_status": report["quality_status"],
        "artifact": str(artifact),
        "sha256": hashfile(artifact),
        "receipt": report["receipt"],
        "access": access(r),
        "output": report["output"],
        "plan_file": report["plan_file"],
        "resources": report["resources"],
    }
    save(Path(report["output"]) / "trial.json", result)
    if not verified:
        from .measurement import mark_failure

        mark_failure(r.store, report["run_id"], 0)
        err = WorkError("recipe_check_failed", "试用步骤执行完成，但验收条件未全部通过。", checks=checks)
        raise learning.failure(
            r.store, err, "workbench", rid=report["run_id"], phase="trial_check", origin=r.origin
        )
    return result


def register(sub):
    from .cli import location, runner

    for name in ["issues", "feedback-history"]:
        q = sub.add_parser(
            name,
            help="Review redacted local observations"
            if name == "issues"
            else "Read explicit local feedback, including its short reason",
        )
        q.add_argument("op", nargs="?", default="")
        q.add_argument("--run", default="")
        q.add_argument("--limit", type=int, default=20)
        q.add_argument("--repairs", action="store_true")
        q.set_defaults(
            handler=lambda a: {
                "items": learning.history(
                    Store(), a.op, a.run, a.limit, a.command == "feedback-history", a.repairs
                )
            }
        )
    q = sub.add_parser("feedback", help="Record a quality assessment for an actual run")
    q.add_argument("run_id")
    q.add_argument("--rating", type=int, required=True, choices=range(1, 6))
    q.add_argument("--category", choices=sorted(learning.CATEGORIES), required=True)
    q.add_argument("--reason", default="")
    q.add_argument("--step", type=int)
    q.add_argument("--human", action="store_true", help="Only after actual human feedback")
    q.set_defaults(
        handler=lambda a: {
            "feedback": learning.feedback(
                Store(),
                a.run_id,
                a.rating,
                a.category,
                a.reason,
                a.step,
                reviewer="human" if a.human else "ai",
            )
        }
    )
    q = sub.add_parser("insights", help="Repeated causes and actions from the most recent 100 observations")
    q.add_argument("op", nargs="?", default="")
    q.set_defaults(handler=lambda a: learning.insights(Store(), a.op))
    q = sub.add_parser("recent", help="Recent execution IDs, check failures and repairs")
    q.add_argument("--limit", type=int, default=10)
    q.set_defaults(handler=lambda a: {"runs": learning.recent(Store(), a.limit)})
    q = sub.add_parser(
        "trial", help="Run and verify an offline, self-contained trial without claiming a human preference"
    )
    location(q)
    q.set_defaults(handler=lambda a: trial(runner(a)))
