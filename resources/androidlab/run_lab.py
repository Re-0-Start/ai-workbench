"""Disposable Linux Android SDK test runner. Only the generated, pinned plan is accepted."""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import secrets
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
import zlib

_PLAN_SHA = "__AIWB_PLAN_SHA256__"
_IMAGE = "system-images/android-36/google_apis/x86_64"
_PACKAGE = r"[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+"
_LOOPBACK = "127.0.0.1"


def _load_plan(base, home):
    plan = base / "plan.json"
    apk = base / "subject.apk"
    if (plan.is_symlink() or apk.is_symlink() or not plan.is_file() or not apk.is_file()
            or plan.stat().st_size > 32768 or not 0 < apk.stat().st_size <= 32 * 1024**2):
        raise ValueError("Missing or oversized test files")
    data = plan.read_bytes()
    if hashlib.sha256(data).hexdigest() != _PLAN_SHA:
        raise ValueError("Test plan changed")
    config = json.loads(data)
    owner, activity = config["package"], config["activity"]
    if (not re.fullmatch(_PACKAGE, owner) or not re.fullmatch(_PACKAGE, activity)
            or not activity.startswith(owner + ".") or not 1 <= len(config["steps"]) <= 16):
        raise ValueError("Invalid test configuration")
    with apk.open("rb") as src:
        payload = src.read(32 * 1024**2 + 1)
    if len(payload) > 32 * 1024**2 or hashlib.sha256(payload).hexdigest() != config["sha256"]:
        raise ValueError("APK changed")
    (home / "subject.apk").write_bytes(payload)
    return config


def _preflight():
    if sys.platform != "linux" or platform.machine() != "x86_64" or os.geteuid() == 0:
        raise RuntimeError("Requires a non-root Linux x86_64 test environment")
    if set(os.listdir("/sys/class/net")) != {"lo"} or Path("/dev/bus/usb").exists():
        raise RuntimeError("Requires loopback only and no USB passthrough")
    sdk = Path(os.environ.get("ANDROID_HOME", ""))
    if not sdk.is_absolute() or not (sdk / _IMAGE / "system.img").is_file():
        raise RuntimeError("Requires Android SDK with API 36 google_apis x86_64")
    for tool, binary, minimum in (("platform-tools", "adb", (37, 0, 0)), ("emulator", "emulator", (36, 5, 11))):
        props = (sdk / tool / "source.properties").read_text("utf8", errors="replace")
        rev = re.search(r"(?m)^Pkg.Revision\s*=\s*(\d+)\.(\d+)\.(\d+)", props)
        if not rev or tuple(map(int, rev.groups())) < minimum or not (sdk / tool / binary).is_file():
            raise RuntimeError(f"Requires compatible {tool}")
    if shutil.disk_usage("/tmp").free < 6 * 1024**3:
        raise RuntimeError("Requires 6 GiB of temporary space")
    return sdk


def _environment(home, sdk, port):
    android = home / ".android"
    for path in (android / "avd", home / "tmp", home / "discovery"):
        path.mkdir(parents=True)
    return {
        "HOME": str(home), "USERPROFILE": str(home), "APPDATA": str(home), "LOCALAPPDATA": str(home),
        "TMPDIR": str(home / "tmp"), "TEMP": str(home / "tmp"), "TMP": str(home / "tmp"),
        "PATH": f"{sdk}/platform-tools:{sdk}/emulator:/usr/bin:/bin", "LANG": "C.UTF-8",
        "ANDROID_HOME": str(sdk), "ANDROID_SDK_ROOT": str(sdk), "ANDROID_SDK_HOME": str(home),
        "ANDROID_USER_HOME": str(android), "ANDROID_EMULATOR_HOME": str(android),
        "ANDROID_AVD_HOME": str(android / "avd"), "ANDROID_EMULATOR_DISCOVERY_DIR": str(home / "discovery"),
        "ANDROID_EMU_DISABLE_CRASHHANDLER": "1", "ANDROID_ADB_SERVER_PORT": str(port),
        "ANDROID_ADB_SERVER_ADDRESS": _LOOPBACK, "ADB_SERVER_SOCKET": f"tcp:{_LOOPBACK}:{port}",
        "ADB_MDNS": "0", "ADB_USB": "0", "ADB_EMU": "0", "ADB_MDNS_AUTO_CONNECT": "0",
    }


def _emulator(binary, env, name, console, bridge):
    avd = Path(env["ANDROID_AVD_HOME"])
    folder = avd / (name + ".avd")
    folder.mkdir()
    (avd / (name + ".ini")).write_text(
        f"avd.ini.encoding=UTF-8\npath={folder}\ntarget=android-36\n", encoding="utf8")
    (folder / "config.ini").write_text(
        f"AvdId={name}\navd.ini.displayname={name}\nimage.sysdir.1={_IMAGE}/\n"
        "abi.type=x86_64\nhw.cpu.arch=x86_64\nhw.cpu.ncore=2\nhw.ramSize=2048\n"
        "hw.lcd.width=720\nhw.lcd.height=1280\nhw.lcd.density=320\nhw.gps=no\n"
        "hw.camera.back=none\nhw.camera.front=none\nhw.audioInput=no\nhw.audioOutput=no\n"
        "hw.sdCard=no\nskin.name=720x1280\ndisk.dataPartition.size=2048M\n"
        "tag.id=google_apis\ntag.display=Google APIs\nPlayStore.enabled=false\n", encoding="utf8")
    return [
        str(binary), "-avd", name, "-ports", f"{console},{bridge}", "-accel", "on", "-gpu", "swiftshader",
        "-no-window", "-no-snapshot", "-no-boot-anim", "-no-audio", "-no-sim", "-no-passive-gps",
        "-no-metrics", "-crash-report-mode", "disabled", "-camera-back", "none", "-camera-front", "none",
        "-network-user-mode-options", "restrict=on,ipv6=off", "-wifi-user-mode-options", "restrict=on,ipv6=off",
        "-dns-server", _LOOPBACK, "-feature", "-WiFiPacketStream,-BluetoothEmulation,-Uwb,-NetsimWebUi,-NetsimCliUi",
    ]


def _ports():
    for _ in range(48):
        console = 5586 + 2 * secrets.randbelow(48)
        try:
            with socket.socket() as tcp, socket.socket() as adb, socket.socket() as server:
                tcp.bind((_LOOPBACK, console))
                adb.bind((_LOOPBACK, console + 1))
                server.bind((_LOOPBACK, 18000 + secrets.randbelow(13000)))
                return console, server.getsockname()[1]
        except OSError:
            continue
    raise RuntimeError("No private ports available")


def _running(process):
    # Retain the group leader's PID until all children have been stopped.
    flags = os.WEXITED | os.WNOHANG | os.WNOWAIT
    return os.waitid(os.P_PID, process.pid, flags) is None


@contextmanager
def _service(args, home, env):
    # Own a fresh process group and only shut down this group.
    with subprocess.Popen(args, cwd=home, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL, start_new_session=True) as process:
        try:
            yield process
        finally:
            try:
                os.killpg(process.pid, signal.SIGTERM)
                end = time.monotonic() + 12
                while _running(process) and time.monotonic() < end:
                    time.sleep(0.2)
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait(timeout=5)


def _owns_port(process, port):
    """Only accept a loopback listener held by our direct child or its emulator subprocess."""
    if not _running(process):
        raise RuntimeError("Private service exited")
    root = Path("/proc") / str(process.pid)
    endpoint = f"0100007F:{port:04X}"
    sockets = set()
    for line in (root / "net/tcp").read_text("ascii").splitlines()[1:]:
        row = line.split()
        if row[1] == endpoint and row[3] == "0A":
            sockets.add("socket:[" + row[9] + "]")
    if not sockets:
        return False
    children = (root / "task" / str(process.pid) / "children").read_text("ascii").split()
    for pid in [str(process.pid), *children]:
        try:
            if os.getpgid(int(pid)) != process.pid:
                continue
            for fd in (Path("/proc") / pid / "fd").iterdir():
                try:
                    if os.readlink(fd) in sockets:
                        return True
                except FileNotFoundError:
                    continue
        except (FileNotFoundError, ProcessLookupError):
            continue
    raise RuntimeError("Listener does not belong to this test")


def _wait_port(process, port, timeout):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if _owns_port(process, port):
            return
        time.sleep(0.3)
    raise TimeoutError("Private service was not ready")


class _Device:
    def __init__(self, adb, home, env, server, vm, console, name):
        self.home, self.env = home, env
        self.server, self.vm, self.console, self.name = server, vm, console, name
        self.port = int(env["ANDROID_ADB_SERVER_PORT"])
        self.prefix = [str(adb), "-H", _LOOPBACK, "-P", str(self.port), "-s", f"emulator-{console}"]
        self.owner = ""
        self.sequence = 0

    def _adb(self, *args, timeout=15, optional=False):
        if not _owns_port(self.server, self.port) or not _owns_port(self.vm, self.console + 1):
            raise RuntimeError("Isolated service unavailable")
        with tempfile.TemporaryFile(dir=self.home) as stream:
            proc = subprocess.run([*self.prefix, *args], cwd=self.home, env=self.env, timeout=timeout,
                                  stdin=subprocess.DEVNULL, stdout=stream, stderr=subprocess.DEVNULL)
            stream.seek(0)
            data = stream.read(5 * 1024**2 + 1)
        if len(data) > 5 * 1024**2 or (proc.returncode and not optional):
            raise RuntimeError("SDK command failed")
        return data if not proc.returncode else b""

    def boot(self):
        end = time.monotonic() + 180
        while time.monotonic() < end:
            try:
                if self.name.encode() in self._adb("emu", "avd", "name", optional=True, timeout=5).splitlines():
                    if self._adb("shell", "getprop", "sys.boot_completed", optional=True, timeout=5).strip() == b"1":
                        return
            except subprocess.TimeoutExpired:
                pass
            time.sleep(1)
        raise TimeoutError("AVD identity or readiness check failed")

    def install(self, owner):
        if self._adb("shell", "pm", "path", owner, optional=True).strip():
            raise RuntimeError("Package already present")
        status = self._adb("install", "--no-incremental", "-R", "subject.apk", timeout=60)
        if b"Success" not in status.splitlines():
            raise RuntimeError("Test install failed")
        self.owner = owner

    def launch(self, activity):
        status = self._adb("shell", "am", "start", "-W", "-n", f"{self.owner}/{activity}", timeout=35)
        if b"Status: ok" not in status.splitlines():
            raise RuntimeError("Activity startup failed")

    def _focus(self):
        windows = self._adb("shell", "dumpsys", "window", "displays").decode("utf8", "replace")
        current = re.findall(r"mCurrentFocus=Window\{[^}\n]*\bu\d+ ([A-Za-z0-9_.]+)/", windows)
        if current != [self.owner]:
            raise RuntimeError("Unexpected foreground application")

    def view(self):
        self._focus()
        self.sequence += 1
        target = f"/sdcard/aiwb-{self.sequence}.xml"
        self._adb("shell", "uiautomator", "dump", target, timeout=20)
        return self._adb("exec-out", "cat", target)

    def screenshot(self):
        self._focus()
        image = self._adb("exec-out", "screencap", "-p")
        self._focus()
        return image

    def activate(self, x, y):
        if type(x) is not int or type(y) is not int or not (0 <= x < 720 and 0 <= y < 1280):
            raise ValueError("Tap outside the controlled display")
        self._focus()
        self._adb("shell", "input", "tap", str(x), str(y))

    def remove(self):
        if self.owner:
            if b"Success" not in self._adb("uninstall", self.owner, timeout=35).splitlines():
                raise RuntimeError("Test package cleanup failed")
            self.owner = ""


def _locate(xml, owner, step):
    if len(xml) > 1024**2 or b"<!" in xml or b"\0" in xml:
        raise ValueError("Invalid UI tree")
    try:
        root = ET.fromstring(xml.decode("utf8"))
    except (UnicodeError, ET.ParseError):
        raise ValueError("Invalid UI tree") from None
    if root.tag != "hierarchy" or len(root) != 1 or root[0].get("package") != owner:
        raise ValueError("Unexpected foreground application")
    nodes = list(root.iter("node"))
    if len(nodes) > 4096 or any(node.get("package") != owner for node in nodes):
        return False
    matches = [node for node in nodes if node.get("resource-id") == owner + ":id/" + step["id"]]
    if len(matches) != 1:
        return False
    node, action = matches[0], step["action"]
    bounds = re.fullmatch(r"\[(\d{1,4}),(\d{1,4})\]\[(\d{1,4}),(\d{1,4})\]", node.get("bounds", ""))
    if not bounds or node.get("visible-to-user") == "false" or node.get("password") == "true":
        return False
    x, y, right, bottom = map(int, bounds.groups())
    if not (0 <= x < right <= 720 and 0 <= y < bottom <= 1280):
        return False
    if action == "activate":
        if node.get("clickable") == node.get("enabled") == "true":
            return (x + right) // 2, (y + bottom) // 2
        return False
    if action == "text":
        return node.get("text") == step["value"]
    if action in ("enabled", "disabled"):
        return node.get("enabled") == ("true" if action == "enabled" else "false")
    if action in ("checked", "unchecked"):
        return node.get("checkable") == "true" and node.get("checked") == ("true" if action == "checked" else "false")
    return action == "visible"


def _screen_png(image):
    """Check PNG framing, display dimensions, checksums and image-data presence."""
    if not image.startswith(b"\x89PNG\r\n\x1a\n") or len(image) > 5 * 1024**2:
        return False
    pos = 8
    has_pixels = False
    while pos + 12 <= len(image):
        length, kind = struct.unpack_from(">I4s", image, pos)
        end = pos + 8 + length
        if end + 4 > len(image) or zlib.crc32(image[pos+4:end]) != struct.unpack_from(">I", image, end)[0]:
            return False
        if pos == 8 and (kind != b"IHDR" or length != 13 or image[16:24] != struct.pack(">II", 720, 1280)):
            return False
        if kind == b"IDAT" and length:
            has_pixels = True
        if kind == b"IEND":
            return has_pixels and length == 0 and end + 4 == len(image)
        pos = end + 4
    return False


def _play(device, owner, steps, out, retries=3):
    results = []
    screenshots = []
    verdict = "pass"
    for i, step in enumerate(steps):
        record = {"number": i+1, "action": step["action"], "id": step["id"], "status": "skipped"}
        results.append(record)
        if verdict != "pass":
            continue
        try:
            for attempt in range(retries):
                found = _locate(device.view(), owner, step)
                if found:
                    break
                if attempt + 1 < retries:
                    time.sleep(0.4)
            if not found:
                verdict = "fail"
            elif step["action"] == "activate":
                device.activate(*found)
                time.sleep(0.4)
            record["status"] = verdict
            if verdict == "fail" or i == len(steps)-1:
                image = device.screenshot()
                if _screen_png(image):
                    name = f"screen-{i+1:02d}.png"
                    (out / name).write_bytes(image)
                    screenshots.append(name)
                elif verdict == "pass":
                    verdict = "error"
        except (RuntimeError, ValueError, OSError, subprocess.TimeoutExpired):
            verdict = record["status"] = "error"
    return {"verdict": verdict, "results": results, "screenshots": screenshots}


def _report(out, data):
    (out / "result.json").write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf8")
    cases = list(data.get("results", []))
    if data["verdict"] in ("error", "blocked") and not any(c["status"] == "error" for c in cases):
        cases.append({"id": "infrastructure", "action": data.get("phase", "evidence"), "status": "error"})
    counts = {label: str(sum(c["status"] == status for c in cases)) for label, status in (
        ("failures", "fail"), ("errors", "error"), ("skipped", "skipped"))}
    suite = ET.Element("testsuite", name="androidlab", tests=str(len(cases)), **counts)
    for index, case in enumerate(cases, 1):
        node = ET.SubElement(suite, "testcase", classname="androidlab",
                             name=f"{index:02d} {case['action']} {case['id']}")
        if case["status"] != "pass":
            ET.SubElement(node, "failure" if case["status"] == "fail" else case["status"], message=case["status"])
    ET.ElementTree(suite).write(out / "junit.xml", encoding="utf8", xml_declaration=True)


def _execute(home, sdk, plan, out, result):
    console, port = _ports()
    env = _environment(home, sdk, port)
    adb = sdk / "platform-tools/adb"
    name = "Lab" + secrets.token_hex(8)
    args = _emulator(sdk / "emulator/emulator", env, name, console, console+1)
    result["phase"] = "private_adb"
    with _service([str(adb), "-L", env["ADB_SERVER_SOCKET"], "server", "nodaemon"], home, env) as server:
        _wait_port(server, port, 15)
        result["phase"] = "emulator_boot"
        with _service(args, home, env) as vm:
            _wait_port(vm, console+1, 45)
            device = _Device(adb, home, env, server, vm, console, name)
            device.boot()
            result["phase"] = "install"
            device.install(plan["package"])
            try:
                result["phase"] = "launch"
                device.launch(plan["activity"])
                result.update(phase="ui_steps", executed=True)
                result.update(_play(device, plan["package"], plan["steps"], out))
            finally:
                try:
                    device.remove()
                    result["app_removed"] = True
                except (OSError, RuntimeError, subprocess.TimeoutExpired):
                    result.update(app_removed=False, phase="app_cleanup")
                    raise


def _cancel(*_):
    raise TimeoutError("Disposable test interrupted or timed out")


def main():
    if len(sys.argv) != 1:
        raise SystemExit("No command-line options are supported.")
    base = Path(__file__).resolve().parent
    out = Path(tempfile.mkdtemp(prefix="results-", dir=base))
    result = {"verdict": "blocked", "executed": False, "results": [], "screenshots": [],
              "phase": "environment", "cleanup": "not_required"}
    armed = False
    try:
        sdk = _preflight()
        signal.signal(signal.SIGTERM, _cancel)
        signal.signal(signal.SIGALRM, _cancel)
        signal.alarm(600)
        armed = True
        result["phase"] = "integrity"
        with tempfile.TemporaryDirectory(prefix="aiwb-lab-", dir="/tmp") as tmp:
            result["cleanup"] = "unconfirmed"
            home = Path(tmp)
            plan = _load_plan(base, home)
            result["package_id"] = plan["package"]
            result["sha256"] = plan["sha256"]
            _execute(home, sdk, plan, out, result)
        result["cleanup"] = "complete"
        if result["verdict"] == "pass":
            result["phase"] = "complete"
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as exc:
        result["verdict"] = "blocked" if result["phase"] in ("environment", "integrity") else "error"
        result["reason"] = str(exc) if type(exc) in (RuntimeError, ValueError) else type(exc).__name__
    finally:
        if armed:
            signal.alarm(0)
    _report(out, result)
    print(out / "result.json")
    return {"pass": 0, "fail": 1}.get(result["verdict"], 2)


if __name__ == "__main__":
    raise SystemExit(main())
