"""Automatic implementation selection restricted to measurable identical results."""

from __future__ import annotations
import hashlib, os, platform, sys, time, statistics, tempfile
from pathlib import Path
from .base import ROOT, WorkError, clock, digest, hashfile
from .state import Store

METHODS = ("buffered", "readinto", "native")


def decide(samples, correct, current):
    med = {
        n: statistics.median(times)
        for n, times in samples.items()
        if correct.get(n) and len(times) >= 3 and all(t > 0 for t in times)
    }
    if not med:
        raise WorkError("no_valid_method", "没有候选能通过全部正确性与计时测试。")
    best = min(med, key=med.get)
    if current in med and med[best] > 0.92 * med[current]:
        return current
    return best


def file_hash(path, algorithm, method):
    before = path.stat()
    if method not in METHODS:
        raise WorkError("unknown_method", "摘要算法实现不在登记表内。")
    with path.open("rb") as stream:
        if method == "native":
            h = hashlib.file_digest(stream, algorithm)
        else:
            h = hashlib.new(algorithm)
            if method == "readinto":
                buf = memoryview(bytearray(256 * 1024))
                while n := stream.readinto(buf):
                    h.update(buf[:n])
            else:
                while chunk := stream.read(1024**2):
                    h.update(chunk)
        size = stream.tell()
    after = path.stat()
    if before.st_size != size or after.st_size != size or before.st_mtime_ns != after.st_mtime_ns:
        raise WorkError("input_changed", "计算期间文件有变化。")
    return h.hexdigest(), size


def machine():
    return digest(
        [
            platform.node(),
            platform.machine(),
            platform.processor(),
            sys.version,
            os.cpu_count(),
            hashfile(__file__),
            hashfile(ROOT / "packs/defense.py"),
        ]
    )[:24]


def calibrate(store, force=False):
    key = machine()
    existing = store.check("benchmark:sha:" + key).get("summary")
    if existing and not force:
        return existing
    baseline = existing["selected"] if existing else METHODS[0]
    correct = {method: True for method in METHODS}
    times = {method: [] for method in METHODS}
    corpus = [b"", b"abc", bytes(range(251)) * 261, bytes(range(254)) * 12391]
    with tempfile.TemporaryDirectory(prefix="wb-speed-") as td:
        for idx, data in enumerate(corpus):
            sample = Path(td) / f"fixture-{idx}.bin"
            sample.write_bytes(data)
            for alg in ("sha256", "sha384", "sha512"):
                expected = hashlib.new(alg, data).hexdigest()
                for method in METHODS:
                    correct[method] &= file_hash(sample, alg, method) == (expected, len(data))
        # Rotate order to distribute warm-cache effects. Record wall-clock cost for all methods.
        for i in range(9):
            for method in METHODS[i % 3 :] + METHODS[: i % 3]:
                start = time.perf_counter_ns()
                file_hash(sample, "sha256", method)
                times[method].append(time.perf_counter_ns() - start)
    best = decide(times, correct, baseline)
    med = {k: statistics.median(v) for k, v in times.items()}
    report = {
        "at": clock(),
        "machine_code": key,
        "previous": baseline,
        "selected": best,
        "policy": "12 correctness cases per method, 9 alternating runs, median gain >= 8% to switch",
        "correct": correct,
        "medians_ns": med,
        "samples_ns": times,
        "sample_bytes": len(corpus[-1]),
        "gain_pct": round(100 * (1 - med[best] / med[baseline]), 2),
    }
    store.check("benchmark:sha:" + key, report)
    store.learn(
        "defense.checksum",
        f"本机摘要读取基准选用 {best}。每种实现检查 4 种文件长度与 3 个 SHA 算法，取 9 轮中位数，提升至少 8% 才切换。",
        key,
    )
    return report


def register(sub):
    p = sub.add_parser("optimize", help="Select a verified, byte-identical digest method for this computer")
    p.add_argument("--refresh", action="store_true")
    p.set_defaults(handler=lambda a: {"benchmark": calibrate(Store(), a.refresh)})
