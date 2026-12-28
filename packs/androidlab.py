"""Prepare an offline, signed Android smoke test and a portable SDK runner.

The preparation process never invokes adb, starts an emulator or connects to a server.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import zipfile

__all__ = ["SPECS", "run"]

_OWNER = "dev.aiwb.counter"
_NAME = r"[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+"
_ID = r"[a-zA-Z_][a-zA-Z0-9_]{0,79}"
_ACTIONS = ["visible", "enabled", "disabled", "checked", "unchecked", "text", "activate"]
_DEMO = [
    {"action": "text", "id": "count", "value": "0"},
    {"action": "activate", "id": "plus"},
    {"action": "text", "id": "count", "value": "1"},
    {"action": "activate", "id": "reset"},
    {"action": "text", "id": "count", "value": "0"},
]
_ASSETS = ("AndroidManifest.xml", "res/values/ids.xml", "MainActivity.java", "Counter.java",
           "CounterTest.java", "run_lab.py", "appium_cases.py", "README.md")
_APK_LIMIT = 32 * 1024 * 1024
SPECS = {
    "androidlab.prepare": {
        "summary": "构建签名安卓样例或核验自有 APK，生成独立模拟器回归测试包 / Android emulator test kit",
        "engine": "Android SDK AAPT2 + D8 + apksigner + Java + UI Automator",
        "tags": ["安卓", "手机应用测试", "Android", "原生测试", "Appium", "模拟器", "APK", "UIAutomator", "JUnit"],
        "inputs": {
            "src": {"type": "string", "format": "file",
                    "description": "可选，自有且已授权的无权限独立签名 APK，至多 32 MiB。留空使用内置计数器。"},
            "expected_id": {"type": "string", "pattern": "^" + _NAME + "$", "maxLength": 180,
                            "description": "外部 APK 必填，应用的准确包名"},
            "expected_sha256": {"type": "string", "pattern": "^[A-Fa-f0-9]{64}$",
                                "description": "外部 APK 必填，从可信构建记录获得的 SHA-256"},
            "steps": {"type": "array", "minItems": 1, "maxItems": 16,
                      "description": "外部 APK 必填，内置样例可选。使用资源短名，activate 后紧跟状态断言。仅 text 携带 value，请只使用合成数据。",
                      "items": {"type": "object", "required": ["id", "action"], "additionalProperties": False,
                                "properties": {"id": {"type": "string", "pattern": "^" + _ID + "$"},
                                               "action": {"type": "string", "enum": _ACTIONS},
                                               "value": {"type": "string", "maxLength": 96}}}},
        },
        "required": [], "outputs": ["report", "bundle", "apk", "plan", "runner", "appium_cases", "readme",
                                     "sha256", "signer_sha256", "signature_verified", "package_id", "test_count",
                                     "assertion_count", "fixture", "jvm_model_check", "diagnostics", "verdict", "executed"],
        "requires": ["tool:aapt2", "tool:java"] + ["resource:androidlab/" + item for item in _ASSETS],
        "trusted_input": True, "example": {},
    }
}


def _validate(p):
    if set(p) - SPECS["androidlab.prepare"]["inputs"].keys():
        raise ValueError("只可传入 APK、包名、摘要与测试步骤。")
    supplied = "src" in p
    if supplied != ("expected_id" in p) or supplied != ("expected_sha256" in p) or supplied and "steps" not in p:
        raise ValueError("外部 APK 需要同时指定 src、expected_id、expected_sha256 和 steps。")
    owner, steps = p.get("expected_id", _OWNER), p.get("steps", _DEMO)
    if (not isinstance(owner, str) or len(owner) > 180 or not re.fullmatch(_NAME, owner)
            or owner.lower().startswith(("android.", "com.android.", "com.google.", "io.appium."))):
        raise ValueError("请输入自有测试应用包名。")
    if supplied and (not isinstance(p["expected_sha256"], str)
                     or not re.fullmatch(r"[0-9a-fA-F]{64}", p["expected_sha256"])):
        raise ValueError("APK 摘要格式无效。")
    if not isinstance(steps, list) or not 1 <= len(steps) <= 16:
        raise ValueError("测试步骤须为 1 至 16 项。")
    for i, step in enumerate(steps):
        if not isinstance(step, dict):
            raise ValueError("步骤须为 JSON 对象。")
        action = step.get("action")
        required = {"id", "action", "value"} if action == "text" else {"id", "action"}
        value = step.get("value", "")
        if (set(step) != required or action not in _ACTIONS or not isinstance(step["id"], str)
                or not re.fullmatch(_ID, step["id"]) or not isinstance(value, str) or len(value) > 96
                or any(not char.isprintable() for char in value)):
            raise ValueError("步骤只接受资源短名和固定动作，只有 text 可传预期显示文字。")
        if action == "activate" and (i == len(steps)-1 or i and steps[i-1]["action"] == "activate"):
            raise ValueError("每次 activate 之后必须紧跟一次状态断言。")
        if not supplied and (step["id"] not in {"count", "plus", "reset"}
                             or step["id"] == "count" and action == "activate"):
            raise ValueError("内置计数器仅有 count、plus、reset，count 不可点击。")
    return owner, steps


def _copy_apk(src, dest, expected):
    if src.suffix.lower() != ".apk" or not 0 < src.stat().st_size <= _APK_LIMIT:
        raise ValueError("只支持至多 32 MiB 的独立 APK。")
    with src.open("rb") as stream:
        data = stream.read(_APK_LIMIT + 1)
    if len(data) > _APK_LIMIT or hashlib.sha256(data).hexdigest() != expected.lower():
        raise ValueError("APK 与已批准构建的 SHA-256 不一致。")
    dest.write_bytes(data)


def _sdk_level(info, names):
    """Accept absent fields and matching aliases, reject ambiguous SDK declarations."""
    levels = set()
    for raw in re.findall(rf"(?m)^[ \t]*(?:{names})[ \t]*:([^\r\n]*)", info):
        match = re.fullmatch(r"'([0-9]+)'", raw.strip())
        if not match:
            raise ValueError("APK 的 SDK 版本声明格式无效。")
        levels.add(int(match[1]))
    if len(levels) > 1:
        raise ValueError("APK 的 SDK 版本声明相互矛盾。")
    return next(iter(levels), None)


def _metadata(info, owner):
    packages = re.findall(r"(?m)^package: name='([^']+)'", info)
    activities = re.findall(r"(?m)^launchable-activity: name='([^']+)'", info)
    if (packages != [owner] or not re.fullmatch(_NAME, owner)
            or owner.lower().startswith(("android.", "com.android.", "com.google.", "io.appium."))):
        raise ValueError("APK 包名与已授权测试目标不一致。")
    if (len(activities) != 1 or not activities[0].startswith(owner + ".")
            or len(activities[0]) > 240 or not re.fullmatch(_NAME, activities[0])):
        raise ValueError("需要同包内唯一的标准启动 Activity。")
    if re.search(r"(?mi)^\s*uses-permission|^package:[^\r\n]*\bsplit='|^uses-split:", info):
        raise ValueError("测试包只接受无权限、无需分包的独立 APK。")
    minimum = _sdk_level(info, "minSdkVersion|sdkVersion")
    target = _sdk_level(info, "targetSdkVersion")
    arch = re.search(r"(?m)^native-code:([^\r\n]+)", info)
    if ((minimum is not None and minimum > 36) or (target is not None and target < 28)
            or (arch and "'x86_64'" not in arch[1])):
        raise ValueError("此 APK 与 API 36 x86_64 测试环境不兼容。")
    return activities[0]


def _env(folder):
    env = {key: os.environ[key] for key in ("SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT",
                                           "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "OS")
           if key in os.environ}
    for key in ("HOME", "USERPROFILE", "TEMP", "TMP", "TMPDIR", "APPDATA", "LOCALAPPDATA",
                "ANDROID_USER_HOME", "ANDROID_SDK_HOME"):
        env[key] = str(folder)
    env["PATH"] = str(Path(env.get("SYSTEMROOT", "C:/Windows")) / "System32") if os.name == "nt" else "/usr/bin:/bin"
    env["LANG"] = "C.UTF-8"
    return env


def _invoke(args, cwd, *, password=None):
    env = _env(cwd)
    if password is not None:
        env["AIWB_BUILD_PASS"] = password
    with tempfile.TemporaryFile(dir=cwd) as output:
        proc = subprocess.run([str(a) for a in args], env=env, cwd=cwd, timeout=75,
                              stdout=output, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        output.seek(0)
        data = output.read(1024*1024 + 1)
    if proc.returncode or len(data) > 1024*1024:
        raise RuntimeError(f"{Path(args[0]).stem} 未能完成 {Path(str(args[1])).name[:32]}，请核对本机 Android SDK、JDK 或 APK。")
    return data.decode("utf-8", "replace")


def _java(java, folder):
    return [java, "-Xmx512m", f"-Duser.home={folder}", f"-Djava.io.tmpdir={folder}",
            "-Dfile.encoding=UTF-8", "-XX:-UsePerfData"]


def _build(assets, folder, aapt, java):
    suffix = java.suffix
    sdk = aapt.parents[2]
    platform = sdk / "platforms/android-36/android.jar"
    javac, keytool = (java.with_name(name + suffix) for name in ("javac", "keytool"))
    d8 = aapt.parent / "lib/d8.jar"
    signing = aapt.parent / "lib/apksigner.jar"
    align = aapt.with_name("zipalign" + aapt.suffix)
    if not all(path.is_file() for path in (platform, javac, keytool, d8, signing, align)):
        raise RuntimeError("内置样例需要完整 JDK、Android API 36 平台及 Build Tools。")
    jvm = _java(java, folder)
    opts = [f"-J-Duser.home={folder}", f"-J-Djava.io.tmpdir={folder}", "-J-XX:-UsePerfData"]
    for name in ("gen", "classes", "dex", "checks"):
        (folder / name).mkdir()
    # AAPT2 on Windows may fail to enumerate non-ASCII directories. Use relative paths.
    (folder / "res/values").mkdir(parents=True)
    for name in ("res/values/ids.xml", "AndroidManifest.xml"):
        shutil.copyfile(assets / name, folder / name)
    shutil.copyfile(platform, folder / "android.jar")
    _invoke([aapt, "compile", "--dir", "res", "-o", "res.zip"], folder)
    _invoke([aapt, "link", "-o", "unsigned.apk", "-I", "android.jar", "--manifest",
             "AndroidManifest.xml", "--java", "gen", "res.zip"], folder)
    compiler = [javac, *opts, "-J-Xmx384m", "-encoding", "UTF-8", "-proc:none", "--release", "8"]
    _invoke([*compiler, "-classpath", platform, "-d", "classes", assets / "Counter.java",
             assets / "MainActivity.java", "gen/dev/aiwb/counter/R.java"], folder)
    _invoke([*compiler, "-classpath", "classes", "-d", "checks", assets / "CounterTest.java"], folder)
    checked = _invoke([*jvm, "-cp", os.pathsep.join(["classes", "checks"]), "dev.aiwb.counter.CounterTest"], folder)
    if "MODEL_OK" not in checked.splitlines():
        raise RuntimeError("计数器 JVM 逻辑自检未通过。")
    classes = sorted((folder / "classes").rglob("*.class"))
    _invoke([*jvm, "-cp", d8, "com.android.tools.r8.D8", "--min-api", "28", "--lib", platform,
             "--output", "dex", *classes], folder)
    with zipfile.ZipFile(folder / "unsigned.apk", "a") as z:
        z.write(folder / "dex/classes.dex", "classes.dex")
    _invoke([align, "4", "unsigned.apk", "aligned.apk"], folder)
    password = secrets.token_hex(24)
    _invoke([keytool, *opts, "-genkeypair", "-alias", "fixture", "-keyalg", "RSA", "-keysize", "2048",
             "-keystore", "fixture.p12", "-storetype", "PKCS12", "-storepass:env", "AIWB_BUILD_PASS",
             "-validity", "30", "-dname", "CN=AIWB Disposable Fixture", "-noprompt"], folder, password=password)
    _invoke([*jvm, "-jar", signing, "sign", "--ks", "fixture.p12", "--ks-pass", "env:AIWB_BUILD_PASS",
             "--ks-key-alias", "fixture", "--out", "subject.apk", "aligned.apk"], folder, password=password)


def _inspect(aapt, java, folder, owner):
    signer = aapt.parent / "lib/apksigner.jar"
    if not signer.is_file():
        raise RuntimeError("请安装包含 apksigner.jar 的完整 Android Build Tools。")
    verified = _invoke([*_java(java, folder), "-jar", signer, "verify", "--print-certs", "subject.apk"], folder)
    cert = sorted(set(re.findall(
        r"(?im)^(?:v[0-9.]+ )?Signer(?: #\d+)?:? certificate SHA-256 digest:\s*([0-9a-f]{64})\s*$", verified)))
    if len(cert) != 1:
        raise ValueError("需要一个签名证书可核验的 APK。")
    info = _invoke([aapt, "dump", "badging", "subject.apk"], folder)
    tree = _invoke([aapt, "dump", "xmltree", "subject.apk", "--file", "AndroidManifest.xml"], folder)
    if ("E: manifest" not in tree or re.search(r"(?m)^\s*E: (uses-permission|instrumentation|uses-split)", tree)
            or "android:sharedUserId" in tree):
        raise ValueError("测试对象不得申请权限、声明测试插桩、共享 UID 或依赖分包。")
    return _metadata(info, owner), cert[0].lower()


def _diagnostics(aapt):
    sdk = aapt.parents[2]
    def version(component):
        src = sdk / component / "source.properties"
        if src.is_file():
            result = re.search(r"(?m)^Pkg.Revision\s*=\s*([0-9.]+)", src.read_text("utf8", errors="replace"))
            if result:
                return result[1]
        return "unknown"
    return {
        "host": sys.platform, "emulator": version("emulator"), "platform_tools": version("platform-tools"),
        "android_36_image": (sdk / "system-images/android-36/google_apis/x86_64/system.img").is_file(),
        "target": "disposable Linux x86_64, loopback only, API 36",
        "status": "windows_adb_profile_not_isolated" if sys.platform == "win32" else "preparation_only",
        "detail": ("Windows 的 ADB 可从系统配置定位用户目录。此步骤只生成测试包，未启动或连接设备。"
                   if sys.platform == "win32" else "此步骤只生成测试包，未运行安卓端界面。"),
    }


def run(op, p, ctx):
    if op != "androidlab.prepare":
        raise ValueError("Unknown Android Lab operation")
    owner, steps = _validate(p)
    assets = ctx.root / "resources/androidlab"
    aapt, java = ctx.tool("aapt2"), ctx.tool("java")
    external = "src" in p
    with tempfile.TemporaryDirectory(prefix="aiwb-android-build-") as tmp:
        folder = Path(tmp)
        apk = folder / "subject.apk"
        if external:
            _copy_apk(ctx.file(p["src"]), apk, p["expected_sha256"])
        else:
            _build(assets, folder, aapt, java)
        activity, cert = _inspect(aapt, java, folder, owner)
        sha = hashlib.sha256(apk.read_bytes()).hexdigest()
        plan = {"package": owner, "activity": activity, "sha256": sha, "steps": steps}
        data = (json.dumps(plan, indent=2, ensure_ascii=False) + "\n").encode("utf8")
        (folder / "plan.json").write_bytes(data)
        pin = hashlib.sha256(data).hexdigest()
        for name in ("run_lab.py", "appium_cases.py"):
            code = (assets / name).read_text("utf8").replace("__AIWB_PLAN_SHA256__", pin)
            compile(code, name, "exec")
            (folder / name).write_text(code, encoding="utf8", newline="\n")
        shutil.copyfile(assets / "README.md", folder / "README.md")
        files = {"apk": "subject.apk", "plan": "plan.json", "runner": "run_lab.py",
                 "appium_cases": "appium_cases.py", "readme": "README.md"}
        archive = ctx.out("androidlab.zip")
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as bundle:
            for name in files.values():
                bundle.write(folder / name, name)
        for name in files.values():
            shutil.copyfile(folder / name, ctx.out(name))
    out = {key: str(ctx.out(name)) for key, name in files.items()}
    out.update(bundle=str(archive), verdict="prepared", executed=False, package_id=owner, sha256=sha,
               signature_verified=True, signer_sha256=cert, test_count=len(steps), diagnostics=_diagnostics(aapt),
               assertion_count=sum(step["action"] != "activate" for step in steps),
               jvm_model_check="not_applicable" if external else "pass", fixture=not external)
    report = ctx.out("preparation.json")
    report.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    return {"report": str(report), **out}
