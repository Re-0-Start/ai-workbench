"""Offline QA of build artifacts and test results. Only flutter_test executes project code."""
from __future__ import annotations

import base64
import hashlib
import importlib.util
import json
import math
import os
import plistlib
import re
import struct
import subprocess
import threading
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from urllib.parse import unquote

__all__ = ["SPECS", "run"]

_FILE = {"type": "string", "format": "file"}
_ID = {"type": "string", "minLength": 1, "maxLength": 255, "description": "预期包标识，严格区分大小写"}
_SHA = {"type": "string", "pattern": "^[A-Fa-f0-9]{64}$", "description": "来自可信发布记录的文件 SHA-256"}
_OS = {"type": "string", "pattern": r"^[0-9]{1,5}(\.[0-9]{1,5}){0,3}$", "description": "待测设备系统版本"}
_ANDROID = {
    "src": _FILE, "expected_id": _ID,
    "device_api": {"type": "integer", "minimum": 1, "maximum": 1000, "description": "待测设备的 Android API 级别"},
    "allowed_permissions": {"type": "array", "items": {"type": "string", "minLength": 1, "maxLength": 255},
                            "maxItems": 512, "description": "允许声明的权限。省略则只列清单，空数组禁止所有权限"},
}
_BOX = {"type": "object", "required": ["x", "y", "width", "height"],
        "properties": {k: {"type": "integer", "minimum": int(k in ("width", "height")), "maximum": 32768}
                       for k in ("x", "y", "width", "height")}}
_TEST_OUTPUTS = ["report", "verdict", "counts", "format", "failures", "slowest", "findings"]
_PACKAGE_OUTPUTS = ["report", "sha256", "verdict", "findings"]

SPECS = {
    "appqa.readiness": {
        "summary": "只读检查手机及桌面应用测试工具 / app QA readiness",
        "engine": "Python", "tags": ["环境", "Android SDK", "Flutter", "Windows", "iOS"],
        "inputs": {}, "required": [], "outputs": ["report", "available", "apk_ready", "flutter_ready"],
        "requires": [], "example": {},
    },
    "appqa.android_manifest": {
        "summary": "Android XML 清单权限与 API 兼容检查 / manifest permission review",
        "engine": "ElementTree", "tags": ["安卓", "应用", "权限清单", "SDK", "AndroidManifest"],
        "inputs": _ANDROID, "required": ["src"],
        "outputs": ["report", "verdict", "permissions", "unexpected_permissions", "findings"],
        "requires": [], "example": {"src": "AndroidManifest.xml", "device_api": 34},
    },
    "appqa.apk": {
        "summary": "Android APK 签名、权限及设备兼容检查 / APK metadata and signature verification",
        "engine": "Android SDK AAPT2 + apksigner", "tags": ["安卓", "验签", "安装包", "ABI", "权限"],
        "inputs": {**_ANDROID, "expected_sha256": _SHA,
                   "expected_signer_sha256": {**_SHA, "description": "预期签名证书 SHA-256 指纹，64 位十六进制"},
                   "device_abis": {"type": "array", "items": {"type": "string", "maxLength": 40},
                                   "minItems": 1, "maxItems": 16, "description": "设备支持的 ABI 列表"}},
        "required": ["src"], "outputs": _PACKAGE_OUTPUTS + ["package_id", "permissions", "signature_verified"],
        "requires": ["tool:aapt2", "tool:java"], "example": {"src": "release.apk", "device_api": 35},
    },
    "appqa.ipa": {
        "summary": "iOS IPA 包标识、最低系统和隐私声明检查 / iPhone package review",
        "engine": "plistlib + zipfile", "tags": ["苹果", "iOS", "安装包", "Info.plist", "隐私"],
        "inputs": {"src": _FILE, "expected_id": _ID, "expected_sha256": _SHA, "device_os": _OS,
                   "device_family": {"type": "integer", "minimum": 1, "maximum": 99,
                                     "description": "期望明确声明的 UIDeviceFamily 编号，如 1 或 2"}},
        "required": ["src"], "outputs": _PACKAGE_OUTPUTS + ["bundle_id", "usage_keys", "minimum_os"],
        "requires": [], "example": {"src": "release.ipa", "device_os": "17.5"},
    },
    "appqa.msix": {
        "summary": "Windows 应用包清单与逐块哈希核验 / MSIX Appx block map integrity",
        "engine": "hashlib + zipfile", "tags": ["桌面", "MSIX", "AppX", "Windows", "包完整性"],
        "inputs": {"src": _FILE, "expected_id": _ID, "expected_sha256": _SHA, "device_os": _OS,
                   "expected_arch": {"type": "string", "enum": ["x86", "x64", "arm", "arm64", "x86a64", "neutral"],
                                     "description": "预期清单处理器架构，严格匹配"}},
        "required": ["src"], "outputs": _PACKAGE_OUTPUTS + ["package_id", "block_map_valid", "bad_files"],
        "requires": [], "example": {"src": "desktop.msix", "device_os": "10.0.22631.0"},
    },
    "appqa.test_report": {
        "summary": "汇总测试、定位失败与慢用例 / JUnit, TRX or Flutter JSONL test report",
        "engine": "ElementTree + JSON", "tags": ["单测", "仪器测试", "Android", "Windows", "Flutter", "测试报告"],
        "inputs": {"src": _FILE}, "required": ["src"], "outputs": _TEST_OUTPUTS,
        "requires": [], "example": {"src": "TEST-Reader.xml"},
    },
    "appqa.flutter_test": {
        "summary": "运行已授权 Flutter 项目的本机单元和组件测试 / trusted Flutter unit and widget tests",
        "engine": "Flutter SDK", "tags": ["Flutter", "应用测试", "Dart", "单元测试", "组件测试"],
        "inputs": {"project": {"type": "string", "format": "directory", "description": "已准备依赖的可信 Flutter 项目"},
                   "timeout_seconds": {"type": "integer", "minimum": 15, "maximum": 900, "default": 180}},
        "required": ["project"], "outputs": _TEST_OUTPUTS + ["exit_code"],
        "requires": ["tool:flutter"], "trusted_input": True, "example": {"project": "my_app"},
    },
    "appqa.visual_diff": {
        "summary": "截图像素回归与差异蒙版 / screenshot regression and diff mask",
        "engine": "Pillow", "tags": ["视觉回归", "截图", "UI", "像素对比", "移动端", "桌面"],
        "inputs": {"baseline": _FILE, "candidate": _FILE,
                   "threshold": {"type": "integer", "minimum": 0, "maximum": 255, "default": 0,
                                 "description": "单像素最大通道差超过此值计为变化"},
                   "max_changed_ratio": {"type": "number", "minimum": 0, "maximum": 1, "default": 0,
                                         "description": "允许变化像素占有效面积的比例，0 到 1"},
                   "ignore": {"type": "array", "items": _BOX, "maxItems": 100,
                              "description": "忽略矩形，用左上角 x、y 和 width、height 表示，单位为像素"}},
        "required": ["baseline", "candidate"], "outputs": ["report", "verdict", "diff", "changed_ratio", "bounds"],
        "requires": ["py:PIL"], "example": {"baseline": "baseline.png", "candidate": "current.png", "threshold": 3},
    },
}

_MIB = 1024**2
_MAX_REPORT = 16*_MIB


def _finding(out, code, advice, level="fail"):
    out["findings"].append({"code": code, "level": level, "action": advice})


def _save(ctx, out):
    if "findings" in out:
        levels = {x["level"] for x in out["findings"]}
        out["verdict"] = "fail" if "fail" in levels else "review" if levels else "pass"
    dest = ctx.out("appqa.json")
    dest.write_text(json.dumps(out, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf8")
    return {**out, "report": str(dest)}


def _limited(path, extensions, limit=_MAX_REPORT):
    if path.suffix.lower() not in extensions or not 0 < path.stat().st_size <= limit:
        raise ValueError(f"文件格式或大小不符合要求。支持 {', '.join(extensions)}，上限 {limit // _MIB} MiB")
    return path


def _label(value, length=255):
    if not isinstance(value, str):
        return ""
    text = " ".join(value.split())[:length]
    if re.search(r"(?i)(?:bearer|password|api[_-]?key|token|secret|authorization)\s*[:= ]", text):
        return "[redacted]"
    return text.encode("utf8", "replace").decode("utf8")


def _xml(data):
    try:
        encoding = "utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
        decoded = data.decode(encoding)
        if "\x00" in decoded or re.search(r"<!\s*(?:DOCTYPE|ENTITY)", decoded, re.I):
            raise ValueError("不接受带 DTD、实体声明或空字节的 XML")
        root = ET.fromstring(decoded)
    except (ET.ParseError, UnicodeError) as exc:
        raise ValueError("XML 无法解析，请提供 UTF-8 或含 BOM 的 UTF-16 文件") from exc
    for i, element in enumerate(root.iter()):
        if i > 200_000:
            raise ValueError("XML 节点过多")
        element.tag = element.tag.rsplit("}", 1)[-1]
    return root


def _version(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,5}(?:\.[0-9]{1,5}){0,3}", value):
        return None
    parts = [int(v) for v in value.split(".")]
    return tuple(parts + [0]*(4-len(parts)))


def _check_os(out, p):
    minimum = _version(out["minimum_os"])
    if minimum is None:
        _finding(out, "minimum_os", "确认发布清单声明了有效的最低系统版本。", "review")
    elif "device_os" in p:
        device = _version(p["device_os"])
        if not device:
            raise ValueError("无效系统版本")
        if device < minimum:
            _finding(out, "device_os", "目标设备系统版本低于声明下限，请核对测试机版本。")


def _identity(out, p, key="package_id"):
    if not out[key]:
        _finding(out, "missing_id", "核对最终构建产物的应用标识。", "review")
    if "expected_id" in p and p["expected_id"] != out[key]:
        _finding(out, "expected_id", "应用标识与预期不符，请确认所选发布渠道与构建变体。")


def _zip_index(data):
    # Check central-directory size before ZipFile builds a list of every entry.
    with data.open("rb") as stream:
        stream.seek(max(0, data.stat().st_size-65633))
        tail = stream.read()
    at = tail.rfind(b"PK\x05\x06")
    if at < 0 or len(tail)-at < 22:
        raise ValueError("未找到有效的应用包 ZIP 目录")
    disk, first, count, total, size, _, comment = struct.unpack_from("<4H2IH", tail, at+4)
    if at >= 20 and tail[at-20:at-16] == b"PK\x06\x07":
        # MakeAppx writes ZIP64 even for small packages. Read the fixed-size EOCD
        # used by Python's zipfile, and keep the same resource caps as plain ZIP.
        if at < 76:
            raise ValueError("ZIP64 目录不完整")
        _, disk64, offset64, disks = struct.unpack_from("<4sLQL", tail, at-20)
        tag, length, _, _, disk, first, count, total, size, _ = struct.unpack_from("<4sQ2H2L4Q", tail, at-76)
        if (disk64 or disks != 1 or tag != b"PK\x06\x06" or length != 44 or
                offset64 != data.stat().st_size-len(tail)+at-76):
            raise ValueError("ZIP64 目录不符合单卷标准格式")
    if disk or first or count != total or total > 60000 or size > 16*_MIB or len(tail)-at != comment+22:
        raise ValueError("不支持分卷、超大或破损的应用包目录")


def _members(z):
    files, seen, expanded = {}, set(), 0
    for entry in z.infolist():
        name = entry.filename
        parts = name.rstrip("/").split("/")
        if (len(seen) >= 60000 or len(name) > 1024 or "\\" in name or ":" in name or
                entry.orig_filename != name or any(c in ("", ".", "..") for c in parts) or
                name in seen or entry.flag_bits & 1 or entry.compress_type not in (0, 8)):
            raise ValueError("应用包存在异常路径、重名、加密或不支持的压缩条目")
        seen.add(name)
        expanded += entry.file_size
        if expanded > 2048*_MIB:
            raise ValueError("应用包展开大小超出 2 GiB")
        if not entry.is_dir():
            files[name] = entry
    return files


def _metadata(z, files, key, limit=4*_MIB):
    if key not in files or not 0 < files[key].file_size <= limit:
        raise ValueError(f"缺少或超出限制的包内元数据文件 {Path(key).name}")
    return z.read(files[key])


def _verify_crc(z, files):
    for entry in files.values():
        with z.open(entry) as stream:
            while stream.read(_MIB):
                pass


def _package(name, p, ctx):
    extensions = {"apk": (".apk",), "ipa": (".ipa",), "msix": (".appx", ".msix")}
    path = _limited(ctx.file(p["src"]), extensions[name], 1024*_MIB)
    _zip_index(path)
    with path.open("rb") as stream:
        sha = hashlib.file_digest(stream, "sha256").hexdigest()
    out = {"findings": [], "sha256": sha, "bytes": path.stat().st_size}
    if "expected_sha256" in p and sha != p["expected_sha256"].lower():
        _finding(out, "expected_sha256", "文件 SHA-256 与发布记录不一致，请核对构建产物。")
    try:
        with zipfile.ZipFile(path) as z:
            files = _members(z)
            out["file_count"] = len(files)
            if name == "msix":
                _msix(z, files, p, out)
            else:
                _verify_crc(z, files)
                if name == "ipa":
                    _ipa(z, files, p, out)
                else:
                    if "AndroidManifest.xml" not in files or files["AndroidManifest.xml"].file_size > 8*_MIB:
                        raise ValueError("APK 缺少清单或清单超出限制")
                    _apk(path, p, ctx, out)
    except (zipfile.BadZipFile, EOFError, NotImplementedError) as exc:
        raise ValueError("无法读取应用包，目录、文件或 CRC 校验异常") from exc
    return _save(ctx, out)


def _process(args, cwd, timeout, extra_env=None):
    keys = ("SystemRoot", "WINDIR", "COMSPEC", "TEMP", "TMP", "USERPROFILE", "HOME", "LOCALAPPDATA",
            "APPDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "PATH", "PATHEXT", "PUB_CACHE")
    env = {key: os.environ[key] for key in keys if key in os.environ}
    env.update(extra_env or {})
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.Popen([str(x) for x in args], cwd=cwd, env=env,
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            creationflags=flags, shell=False)
    data = bytearray()

    def drain():
        while len(data) <= _MAX_REPORT:
            block = proc.stdout.read1(65536)
            if not block:
                break
            data.extend(block)

    reader = threading.Thread(target=drain, daemon=True)
    reader.start()
    try:
        reader.join(timeout)
        if reader.is_alive():
            raise RuntimeError("测试工具超时，请检查依赖、测试时长及本地 SDK。")
        if len(data) > _MAX_REPORT:
            raise RuntimeError("测试工具输出超过 16 MiB，缩小测试范围后重试。")
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError("测试工具未按时退出。") from exc
    finally:
        if proc.poll() is None:
            if os.name == "nt":
                # Limit cleanup to the child process launched for this request and its descendants.
                try:
                    subprocess.run([str(Path(os.environ["SystemRoot"])/"System32"/"taskkill.exe"),
                                    "/PID", str(proc.pid), "/T", "/F"], stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   timeout=5, creationflags=flags, check=False)
                except (OSError, subprocess.TimeoutExpired):
                    pass
            if proc.poll() is None:
                proc.kill()
            proc.wait(timeout=5)
        reader.join(2)
        if not reader.is_alive():
            proc.stdout.close()
    return proc.returncode, data.decode("utf8", "replace")


def _apk(path, p, ctx, out):
    aapt2 = ctx.tool("aapt2")
    signer = aapt2.parent / "lib" / "apksigner.jar"
    if not signer.is_file():
        raise RuntimeError("缺少 Android Build Tools 中的 lib/apksigner.jar")
    code, text = _process([aapt2, "dump", "badging", path], ctx.output, 60)
    if code != 0:
        raise ValueError("AAPT2 无法读取 APK 清单，请核对包格式及 Android Build Tools。")
    lines = [line.strip() for line in text.splitlines()]
    package = next((line for line in lines if line.startswith("package:")), "")
    if not package:
        raise ValueError("未找到有效的 APK 包标识")

    def field(text, name):
        match = re.search(r"(?:^|\s)"+name+r"='([^']*)'", text)
        return _label(match[1]) if match else ""

    def sdk_value(*prefixes):
        value = next((x.split(":", 1)[1].strip("' ") for x in lines if x.startswith(prefixes)), "")
        return _integer(value)

    permissions = {field(line, "name") for line in lines if line.startswith(
        ("uses-permission:", "uses-permission-sdk-23:", "uses-permission-sdk-m:"))}
    abis = {x for line in lines if line.startswith("native-code:") for x in re.findall(r"'([A-Za-z0-9_-]+)'", line)}
    code, signature = _process([ctx.tool("java"), "-Xmx384m", "-jar", signer, "verify", "--verbose",
                                "--print-certs", "--in", path], ctx.output, 90)
    certs = sorted({s.lower() for s in re.findall(
        r"(?im)^(?:v[0-9.]+ )?Signer(?: #\d+)?:? certificate SHA-256 digest:\s*([a-f0-9]{64})\s*$", signature)})
    schemes = sorted(set(re.findall(r"(?im)^Verified using (v[0-9.]+) scheme [^\r\n]*:\s*true", signature)))
    out.update(package_id=field(package, "name"), version_code=field(package, "versionCode"),
               version_name=field(package, "versionName"), split=field(package, "split"),
               min_sdk=sdk_value("minSdkVersion:", "sdkVersion:"), target_sdk=sdk_value("targetSdkVersion:"),
               debuggable="application-debuggable" in lines, abis=sorted(abis),
               permissions=sorted(permissions - {""}), signature_verified=code == 0,
               signer_sha256=certs, verified_schemes=schemes)
    if code:
        _finding(out, "signature", "apksigner 未通过验证。请核对签名构建产物和本地工具状态。")
    elif "expected_signer_sha256" in p and p["expected_signer_sha256"].lower() not in certs:
        _finding(out, "signer_identity", "签名证书与预期指纹不符，请核对受信发布记录。")
    _android_checks(out, p)


def _flutter_paths(entry):
    root = entry.parent.parent
    cache = root/"bin"/"cache"
    return (root, cache/"dart-sdk"/"bin"/"dart.exe", cache/"flutter_tools.snapshot",
            root/"packages"/"flutter_tools"/".dart_tool"/"package_config.json",
            cache/"artifacts"/"engine"/"windows-x64"/"flutter_tester.exe")


def _readiness(ctx):
    def tool(key):
        try:
            value = ctx.tool(key)
            if value.is_file():
                return value
        except (OSError, RuntimeError, KeyError):
            pass
        except Exception as exc:
            # The workbench context distinguishes missing tools from invalid configuration.
            if getattr(exc, "code", None) != "missing_tool":
                raise
        return None

    aapt2, java, flutter = map(tool, ("aapt2", "java", "flutter"))
    apk_ok = bool(aapt2 and java and (aapt2.parent/"lib"/"apksigner.jar").is_file())
    flutter_ok = bool(flutter and all(x.is_file() for x in _flutter_paths(flutter)[1:]))
    flutter_version = ""
    if flutter:
        version_file = flutter.parent/"cache"/"flutter.version.json"
        try:
            flutter_version = _label(json.loads(version_file.read_text(encoding="utf8")).get("flutterVersion"))
        except (OSError, ValueError, AttributeError):
            pass
    optional = {"appqa.apk": apk_ok, "appqa.flutter_test": flutter_ok,
                "appqa.visual_diff": importlib.util.find_spec("PIL") is not None}
    return _save(ctx, {"available": sorted(k for k in SPECS if optional.get(k, True)),
                       "apk_ready": apk_ok, "flutter_ready": flutter_ok,
                       "android_build_tools": aapt2.parent.name if aapt2 else "",
                       "flutter_version": flutter_version, "probe": "file_presence_only"})


def _duration(value):
    if not isinstance(value, str):
        return None
    try:
        if ":" in value:
            match = re.fullmatch(r"(?:(\d+)\.)?(\d+):(\d+):(\d+(?:\.\d+)?)", value)
            if not match:
                return None
            seconds = (int(match[1] or 0)*24 + int(match[2]))*3600 + int(match[3])*60 + float(match[4])
        else:
            seconds = float(value)
        return round(seconds*1000) if math.isfinite(seconds) and 0 <= seconds <= 31536000 else None
    except (ValueError, OverflowError):
        return None


def _summarize(kind, rows, incomplete=False, runner_failed=False):
    counts = {"passed": 0, "failed": 0, "errors": 0, "skipped": 0, "total": len(rows)}
    failures, timed = [], []
    for row in rows:
        counts[row["status"]] += 1
        if row["status"] in ("failed", "errors") and len(failures) < 50:
            failures.append(row)
        if row["duration_ms"] is not None and row["status"] != "skipped":
            timed.append(row)
    timed.sort(key=lambda x: x["duration_ms"], reverse=True)
    out = {"findings": [], "format": kind, "counts": counts, "failures": failures, "slowest": timed[:10]}
    if counts["failed"] or counts["errors"]:
        _finding(out, "test_failures", "按失败用例名称回查本机原报告，先处理运行错误，再验证断言。")
    if runner_failed:
        _finding(out, "runner_failed", "测试进程或套件报告失败，请检查本机测试环境和原始报告。")
    if incomplete:
        _finding(out, "incomplete", "用例状态或汇总数据不完整，请重新导出完整报告。", "review")
    if not counts["total"] or counts["total"] == counts["skipped"]:
        _finding(out, "no_tests", "没有实际执行的可见用例，请检查测试发现范围和跳过条件。", "review")
    return out


def _row(name, status, duration, suite=""):
    return {"name": _label(name) or "(unnamed)", "status": status,
            "suite": _label(suite), "duration_ms": duration}


def _xml_report(root):
    rows, incomplete, failed = [], False, False
    if root.tag in ("testsuite", "testsuites"):
        kind = "junit"
        for node in root.iter("testcase"):
            tags = {child.tag for child in node}
            declared = node.get("status", "").lower()
            status = ("errors" if "error" in tags or declared in ("error", "aborted") else
                      "failed" if "failure" in tags or declared in ("failure", "failed") else
                      "skipped" if "skipped" in tags or declared in ("disabled", "notrun", "skipped")
                      else "passed")
            if status == "passed" and declared not in ("", "passed", "ok", "success", "run", "completed"):
                incomplete = True
            rows.append(_row(node.get("name"), status, _duration(node.get("time")), node.get("classname")))
        # Process children first. Propagate actual case counts, never a suite's declaration.
        subtree = {}
        for suite in reversed(list(root.iter())):
            observed = int(suite.tag == "testcase") + sum(subtree.pop(child) for child in suite)
            subtree[suite] = observed
            if suite.tag not in ("testsuite", "testsuites"):
                continue

            for key in ("errors", "failures"):
                raw = suite.get(key)
                if raw is None:
                    continue
                if not (raw.isascii() and raw.isdecimal()):
                    incomplete = True
                elif raw.count("0") < len(raw):
                    failed = True

            if suite.get("tests") is not None:
                expected = _integer(suite.get("tests"))
                # Preserve the existing non-root direct-case check.
                if suite is not root and suite.find("testsuite") is None:
                    incomplete |= expected != len(suite.findall("testcase"))
                incomplete |= expected != observed
    elif root.tag == "TestRun":
        kind = "trx"
        outcomes = {"passed": "passed", "failed": "failed", "notexecuted": "skipped",
                    "aborted": "errors", "error": "errors", "timeout": "errors",
                    "notrunnable": "errors", "inconclusive": "skipped"}
        for node in root.findall("Results/UnitTestResult"):
            outcome = node.get("outcome", "").lower()
            incomplete |= outcome not in outcomes or outcome == "inconclusive"
            rows.append(_row(node.get("testName"), outcomes.get(outcome, "errors"), _duration(node.get("duration"))))
        summary = root.find("ResultSummary")
        if summary is not None:
            failed = summary.get("outcome", "").lower() in ("aborted", "failed", "error", "timeout")
            counters = summary.find("Counters")
            if counters is not None:
                if counters.get("total") is not None:
                    incomplete |= _integer(counters.get("total")) != len(rows)
                failed |= any((_integer(counters.get(k)) or 0) > 0 for k in ("failed", "error", "timeout", "aborted"))
    else:
        raise ValueError("仅支持 JUnit testsuite、testsuites 或 TRX TestRun 文档")
    if len(rows) > 50000:
        raise ValueError("报告超过 50000 个用例，请按测试套件拆分")
    has_failure = any(row["status"] in ("failed", "errors") for row in rows)
    return _summarize(kind, rows, incomplete, failed and not has_failure)


def _flutter_report(text, exit_code=None):
    states = {}
    done = None
    incomplete = False
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except (json.JSONDecodeError, RecursionError):
            if exit_code is None:
                raise ValueError("请输入每行一个事件的 Flutter JSON 测试报告") from None
            continue
        if isinstance(event, list) and event and all(isinstance(x, dict) and "event" in x for x in event):
            # The Flutter CLI intersperses [test.startedProcess] notifications.
            continue
        if not isinstance(event, dict):
            raise ValueError("无效 Flutter 事件")
        kind = event.get("type")
        if kind == "done":
            incomplete |= done is not None
            done = event.get("success")
            continue
        if kind not in ("testStart", "testDone", "error"):
            continue
        test = event.get("test", {})
        if not isinstance(test, dict):
            raise ValueError("Flutter 事件缺少测试对象")
        key = test.get("id") if kind == "testStart" else event.get("testID")
        if type(key) is not int or len(states) > 50000:
            raise ValueError("无效或过大的 Flutter 测试报告")
        state = states.setdefault(key, {})
        value = event.get("time")
        timestamp = value if type(value) is int and 0 <= value < 31536000000 else None
        if kind == "testStart":
            incomplete |= "name" in state
            state.update(name=test.get("name"), start=timestamp)
        elif kind == "error":
            state["error"] = "failed" if event.get("isFailure") is True else "errors"
        else:
            incomplete |= "end" in state
            state.update(result=event.get("result"), hidden=event.get("hidden") is True,
                         skipped=event.get("skipped") is True, end=timestamp)
    rows = []
    if not states and done is None and exit_code is None:
        raise ValueError("未检测到 Flutter 测试结果事件")
    for state in states.values():
        status = state.get("error") or {"success": "passed", "failure": "failed", "error": "errors"}.get(state.get("result"))
        incomplete |= "name" not in state or "end" not in state or status is None
        if state.get("hidden") and status == "passed":
            continue
        if status is None:
            continue
        if state.get("skipped") and status == "passed":
            status = "skipped"
        start, end = state.get("start"), state.get("end")
        duration = end-start if start is not None and end is not None and end >= start else None
        rows.append(_row(state.get("name"), status, duration))
    out = _summarize("flutter", rows, incomplete or type(done) is not bool,
                     done is False or exit_code not in (None, 0))
    if exit_code is not None:
        out["exit_code"] = exit_code
    return out


def _test_report(p, ctx):
    path = _limited(ctx.file(p["src"]), (".xml", ".trx", ".json", ".jsonl", ".ndjson"))
    data = path.read_bytes()
    out = (_xml_report(_xml(data)) if path.suffix.lower() in (".xml", ".trx")
           else _flutter_report(data.decode("utf-8-sig")))
    return _save(ctx, out)


def _flutter_test(p, ctx):
    project = ctx.directory(p["project"])
    for child in ("pubspec.yaml", ".dart_tool/package_config.json", ".dart_tool/package_graph.json", "test"):
        path = project/child
        if not path.resolve().is_relative_to(project) or not (path.is_dir() if child == "test" else path.is_file()):
            raise ValueError("项目须具备 pubspec.yaml、test/ 和 .dart_tool 下的 package_config.json、package_graph.json")
    root, dart, snapshot, config, tester = _flutter_paths(ctx.tool("flutter"))
    if not all(path.is_file() for path in (dart, snapshot, config, tester)):
        raise RuntimeError("Flutter 本地 Windows 测试缓存不完整，请先准备 SDK。")
    timeout = p.get("timeout_seconds", 180)
    if type(timeout) is not int or not 15 <= timeout <= 900:
        raise ValueError("timeout_seconds 必须在 15 至 900 之间")
    env = {"FLUTTER_ROOT": str(root), "CI": "true", "FLUTTER_SUPPRESS_ANALYTICS": "true",
           "DART_SUPPRESS_ANALYTICS": "true", "HTTP_PROXY": "http://127.0.0.1:1",
           "HTTPS_PROXY": "http://127.0.0.1:1", "NO_PROXY": "localhost,127.0.0.1,::1"}
    args = [dart, f"--packages={config}", snapshot, "--suppress-analytics", "--no-version-check",
            "test", "--machine", "--no-pub", "--concurrency=1", "test"]
    code, text = _process(args, project, timeout, env)
    result = _flutter_report(text, code)
    if code and not result["counts"]["total"]:
        _finding(result, "test_startup", "未取得可用结果，请在本机检查缓存、依赖、项目构建和 test/ 目录。")
    return _save(ctx, result)


def _visual(p, ctx):
    from PIL import Image, ImageChops, ImageDraw

    def load(name):
        path = _limited(ctx.file(p[name]), (".png", ".jpg", ".jpeg", ".webp"), 48*_MIB)
        with Image.open(path, formats=["PNG", "JPEG", "WEBP"]) as image:
            if image.width * image.height > 16000000 or max(image.size) > 32768 or getattr(image, "is_animated", False):
                raise ValueError("仅支持不超过 1600 万像素的单帧截图")
            return image.convert("RGBA").convert("RGBa")

    a, b = load("baseline"), load("candidate")
    if a.size != b.size:
        raise ValueError(f"截图尺寸不同。请统一视口、设备像素比和方向后重试。基准 {a.size}，当前 {b.size}")
    size = a.size
    delta = Image.new("L", size)
    for i in range(4):
        delta = ImageChops.lighter(delta, ImageChops.difference(a.getchannel(i), b.getchannel(i)))
    del a, b
    ignored = draw = None
    for box in p.get("ignore", []):
        x, y, w, h = (box[k] for k in ("x", "y", "width", "height"))
        if x < 0 or y < 0 or w <= 0 or h <= 0 or x+w > size[0] or y+h > size[1]:
            raise ValueError("忽略区域必须完全包含在截图内")
        if draw is None:
            ignored = Image.new("L", size)
            draw = ImageDraw.Draw(ignored)
        draw.rectangle((x, y, x+w-1, y+h-1), fill=255)
    compared = size[0] * size[1]
    if ignored is not None:
        compared = ignored.histogram()[0]
        if not compared:
            raise ValueError("忽略区域覆盖了全部截图，至少保留一个有效像素")
        delta.paste(0, mask=ignored)
    threshold = p.get("threshold", 0)
    maximum = p.get("max_changed_ratio", 0)
    mask = delta.point(lambda v: 255 if v > threshold else 0)
    changed = mask.histogram()[255]
    ratio = changed/compared
    bounds = mask.getbbox()
    out = {"findings": [], "size": list(size), "threshold": threshold, "max_changed_ratio": maximum,
           "changed_pixels": changed, "compared_pixels": compared, "ignored_pixels": size[0]*size[1]-compared,
           "changed_ratio": ratio, "bounds": list(bounds) if bounds else None, "max_delta": delta.getextrema()[1]}
    if ratio > maximum:
        _finding(out, "visual_regression", "优先检查差异矩形内的布局、字体及控件状态，确认后再更新基准。")
    diff = Image.new("RGB", size, "#202832")
    if ignored is not None:
        diff.paste("#497fbe", mask=ignored)
    diff.paste("#ff5549", mask=mask)
    path = ctx.out("visual-diff.png")
    diff.save(path)
    return {**_save(ctx, out), "diff": str(path)}


def _plist(data):
    if data.startswith(b"bplist00"):
        # Avoid huge allocations from malformed binary plist trailers.
        if len(data) < 40 or not 0 < int.from_bytes(data[-24:-16], "big") <= min(len(data), 65536):
            raise ValueError("无效或过大的二进制 plist")
    elif b"<!ENTITY" in data.replace(b"\0", b"").upper():
        raise ValueError("不接受含实体声明的 plist")
    try:
        info = plistlib.loads(data)
    except (ValueError, TypeError, IndexError, RecursionError, OverflowError, plistlib.InvalidFileException) as exc:
        raise ValueError("无法读取应用包中的 plist") from exc
    if not isinstance(info, dict):
        raise ValueError("plist 顶层必须是字典")
    return info


def _ipa(z, files, p, out):
    mains = [k for k in files if re.fullmatch(r"Payload/[^/]+\.app/Info\.plist", k)]
    if len(mains) != 1:
        raise ValueError("IPA 必须有且仅有一个 Payload/*.app/Info.plist")
    base = mains[0][:-len("Info.plist")]
    info = _plist(_metadata(z, files, mains[0]))
    executable = info.get("CFBundleExecutable", "")
    families = info.get("UIDeviceFamily", [])
    if not isinstance(families, list) or any(type(v) is not int for v in families):
        raise ValueError("UIDeviceFamily 必须是整数数组")
    usage_keys = sorted(k for k in info if re.fullmatch(r"NS[A-Za-z0-9]+UsageDescription", k))
    out.update(bundle_id=_label(info.get("CFBundleIdentifier")),
               version=_label(info.get("CFBundleShortVersionString")),
               build=_label(info.get("CFBundleVersion")),
               minimum_os=_label(info.get("MinimumOSVersion")),
               device_families=sorted(set(families)), usage_keys=usage_keys[:256],
               empty_usage_keys=[k for k in usage_keys if not _label(info[k])][:256],
               signature_resources_present=base+"_CodeSignature/CodeResources" in files,
               privacy_manifest_present=base+"PrivacyInfo.xcprivacy" in files,
               privacy_tracking=None, signature_verified=None)
    if out["privacy_manifest_present"]:
        privacy = _plist(_metadata(z, files, base+"PrivacyInfo.xcprivacy"))
        if isinstance(privacy.get("NSPrivacyTracking"), bool):
            out["privacy_tracking"] = privacy["NSPrivacyTracking"]
        elif "NSPrivacyTracking" in privacy:
            _finding(out, "privacy_tracking", "核对 NSPrivacyTracking 布尔值。")
    if (not isinstance(executable, str) or "/" in executable or not executable
            or base+executable not in files or files[base+executable].file_size == 0):
        _finding(out, "executable", "核对 CFBundleExecutable 及主应用中的可执行文件。")
    if not out["bundle_id"] or not out["version"] or not out["build"] or info.get("CFBundlePackageType") != "APPL":
        _finding(out, "bundle_metadata", "检查主应用标识、发布版本、构建号和 APPL 包类型。")
    if out["empty_usage_keys"]:
        _finding(out, "usage_description", "补全为空的隐私用途说明，并核对各语言版本。")
    if "device_family" in p and p["device_family"] not in families:
        _finding(out, "device_family", "请确认 UIDeviceFamily 是否覆盖指定设备类型。", "review")
    _identity(out, p, "bundle_id")
    _check_os(out, p)
    _finding(out, "ios_signing", "在 Apple 构建环境核验签名、授权和可安装性。本次只核对包内容与 CRC。", "review")


_HASHES = {"http://www.w3.org/2001/04/xmlenc#sha256": "sha256",
           "http://www.w3.org/2001/04/xmldsig-more#sha384": "sha384",
           "http://www.w3.org/2001/04/xmlenc#sha512": "sha512"}


def _block_map(z, files, out):
    block_map = _xml(_metadata(z, files, "AppxBlockMap.xml", 8*_MIB))
    method = _HASHES.get(block_map.get("HashMethod"))
    if block_map.tag != "BlockMap" or not method:
        raise ValueError("未知的 MSIX 分块摘要格式")
    names = set()
    bad = set()
    verified = 0
    for node in block_map.findall("File"):
        key = node.get("Name", "").replace("\\", "/")
        if not key or key in names:
            raise ValueError("分块摘要内有重复或空文件名")
        names.add(key)
        if key not in files or node.get("Size") != str(files[key].file_size):
            bad.add(key)
            continue
        blocks = node.findall("Block")
        if len(blocks) != (files[key].file_size + 65535)//65536:
            bad.add(key)
            continue
        whole_hashes = node.findall("FileHash")
        whole_digest = hashlib.new(method) if whole_hashes else None
        with z.open(files[key]) as stream:
            for block in blocks:
                data = stream.read(65536)
                if whole_digest is not None:
                    whole_digest.update(data)
                digest = hashlib.new(method, data).digest()
                if block.get("Hash") != base64.b64encode(digest).decode("ascii"):
                    bad.add(key)
                else:
                    verified += 1
        if whole_digest is not None:
            digest_text = base64.b64encode(whole_digest.digest()).decode("ascii")
            if len(whole_hashes) != 1 or whole_hashes[0].get("Hash") != digest_text:
                bad.add(key)
    excluded = {"AppxBlockMap.xml", "[Content_Types].xml", "AppxSignature.p7x", "AppxMetadata/CodeIntegrity.cat"}
    bad.update(set(files) - names - excluded)
    out.update(block_map_valid=not bad, bad_files=sorted(map(_label, bad))[:32],
               bad_file_count=len(bad), verified_blocks=verified, block_hash=method)
    if bad:
        _finding(out, "block_map", "文件长度、分块数量、哈希或清单覆盖范围异常，请对照原始构建产物重新打包。")


def _msix(z, files, p, out):
    # MakeAppx URL-encodes Unicode and spaces in ZIP entries. The manifest
    # and block map use decoded Windows names. Keep ZipInfo as the read key.
    decoded = {}
    for key, entry in files.items():
        parts = [unquote(segment, errors="strict") for segment in key.split("/")]
        name = "/".join(parts)
        if name in decoded or any(s in ("", ".", "..") or re.search(r"[/\\:\x00]", s) for s in parts):
            raise ValueError("MSIX 文件名解码后包含冲突或无效路径")
        decoded[name] = entry
    files = decoded
    if len({k.casefold() for k in files}) != len(files):
        raise ValueError("应用包包含 Windows 上不区分大小写的重名文件")
    root = _xml(_metadata(z, files, "AppxManifest.xml"))
    identity = root.find("Identity")
    if root.tag != "Package" or identity is None:
        raise ValueError("缺少 MSIX 应用标识")
    families = [{"name": _label(x.get("Name")), "min_version": _label(x.get("MinVersion"))}
                for x in root.findall("Dependencies/TargetDeviceFamily")]
    desktops = [f["min_version"] for f in families if f["name"] == "Windows.Desktop"]
    universal = [f["min_version"] for f in families if f["name"] == "Windows.Universal"]
    legacy = root.findtext("Prerequisites/OSMinVersion", "")
    apps = root.findall("Applications/Application")
    capabilities = {n.get("Name") for n in root.findall("Capabilities/*") if n.get("Name")}
    out.update(package_id=_label(identity.get("Name")), version=_label(identity.get("Version")),
               architecture=_label(identity.get("ProcessorArchitecture")), capabilities=sorted(map(_label, capabilities))[:256],
               application_ids=[_label(x.get("Id")) for x in apps][:128], device_families=families[:64],
               minimum_os=(desktops or universal or [legacy])[0], signature_present="AppxSignature.p7x" in files,
               signature_verified=None)
    _identity(out, p)
    _check_os(out, p)
    if not out["package_id"] or not identity.get("Publisher") or not _version(out["version"]) or out["version"].count(".") != 3:
        _finding(out, "identity", "核对 Identity 的名称、发布者和四段式版本。")
    if "[Content_Types].xml" not in files:
        _finding(out, "content_types", "检查包格式中的 [Content_Types].xml。")
    if p.get("expected_arch", out["architecture"]) != out["architecture"]:
        _finding(out, "expected_arch", "清单声明的处理器架构与预期不符，请检查目标构建。")
    if not apps:
        _finding(out, "applications", "确认是否为框架包或资源包，当前未发现独立应用入口。", "review")
    file_keys = {k.casefold() for k in files}
    for app in apps:
        exe = app.get("Executable", "").replace("\\", "/")
        if exe and exe.casefold() not in file_keys:
            _finding(out, "executable", "清单所列应用可执行文件未在包内找到，请核对入口路径。")
            break
    _block_map(z, files, out)
    _finding(out, "windows_signing", "请在目标 Windows 环境核实签名、证书链及安装策略。分块校验只验证包内一致性。", "review")


def _integer(value):
    return int(value) if isinstance(value, str) and re.fullmatch("[0-9]{1,5}", value) else None


def _android_checks(out, p):
    _identity(out, p)
    unexpected = set(out["permissions"]) - set(p.get("allowed_permissions", out["permissions"]))
    out["unexpected_permissions"] = sorted(unexpected)
    if unexpected:
        _finding(out, "permissions", "核对未列入允许清单的权限和依赖合并结果。")
    if out["debuggable"]:
        _finding(out, "debuggable", "检测到可调试标志，发布前请核对构建变体。", "review")
    if out["min_sdk"] is None or out["target_sdk"] is None:
        _finding(out, "sdk", "清单未完整声明数值 SDK，请复核合并清单或最终 APK。", "review")
    if out["min_sdk"] is not None and p.get("device_api", 100000) < out["min_sdk"]:
        _finding(out, "device_api", "目标 API 低于最低 SDK，选择符合条件的测试环境。")
    if out.get("split"):
        _finding(out, "split", "此 APK 属于分包，需核对完整应用包集合。", "review")
    if out.get("abis") and p.get("device_abis") and set(out["abis"]).isdisjoint(p["device_abis"]):
        _finding(out, "device_abis", "设备 ABI 与包内原生库没有交集，请核对架构或分包选择。")


def _manifest(p, ctx):
    source = _limited(ctx.file(p["src"]), (".xml",), 4*_MIB)
    root = _xml(source.read_bytes())
    if root.tag != "manifest":
        raise ValueError("请选择 AndroidManifest.xml 文本清单")
    ns = "{http://schemas.android.com/apk/res/android}"
    sdk = root.find("uses-sdk")
    app = root.find("application")
    permissions = {node.get(ns+"name") for node in root
                   if node.tag in ("uses-permission", "uses-permission-sdk-23", "uses-permission-sdk-m")
                   and node.get(ns+"name")}
    out = {"findings": [], "package_id": _label(root.get("package")),
           "version_name": _label(root.get(ns+"versionName")), "version_code": _label(root.get(ns+"versionCode")),
           "min_sdk": _integer(sdk.get(ns+"minSdkVersion")) if sdk is not None else None,
           "target_sdk": _integer(sdk.get(ns+"targetSdkVersion")) if sdk is not None else None,
           "debuggable": app is not None and app.get(ns+"debuggable") == "true",
           "permissions": sorted(map(_label, permissions))}
    if any(key.startswith("{http://schemas.android.com/tools}") for node in root.iter() for key in node.attrib):
        _finding(out, "manifest_merge", "包含构建期合并标记，请用合并后的清单或 APK 复查。", "review")
    _android_checks(out, p)
    return _save(ctx, out)


def run(op: str, p: dict, ctx) -> dict:
    if op == "appqa.readiness":
        return _readiness(ctx)
    if op == "appqa.android_manifest":
        return _manifest(p, ctx)
    if op in ("appqa.apk", "appqa.ipa", "appqa.msix"):
        return _package(op.split(".")[1], p, ctx)
    if op == "appqa.test_report":
        return _test_report(p, ctx)
    if op == "appqa.flutter_test":
        return _flutter_test(p, ctx)
    if op == "appqa.visual_diff":
        return _visual(p, ctx)
    raise ValueError(f"Unknown operation {op}")
