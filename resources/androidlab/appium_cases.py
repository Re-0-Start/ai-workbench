"""Optional Appium Python test body for a separately provisioned, disposable CI fixture.

No session creation, discovery, server management or arbitrary WebDriver scripts.
"""
import hashlib
import json
from pathlib import Path
import re
import time

_PLAN_SHA = "__AIWB_PLAN_SHA256__"


def _match(element, action, step):
    if not element.is_displayed() or str(element.get_attribute("password")).lower() == "true":
        return False
    if action == "visible":
        return True
    if action in ("disabled", "enabled"):
        return element.is_enabled() == (action == "enabled")
    if action in ("checked", "unchecked"):
        expected = "true" if action == "checked" else "false"
        return (str(element.get_attribute("checkable")).lower() == "true"
                and str(element.get_attribute("checked")).lower() == expected)
    if action == "text":
        return element.text == step["value"]
    if action == "activate":
        return element.is_enabled() and str(element.get_attribute("clickable")).lower() == "true"
    return False


def check_disposable_fixture(driver, *, fixture_serial, private_adb_port, installed_sha256):
    """The CI fixture supplies its own fresh emulator identity and verified APK digest."""
    raw = Path(__file__).with_name("plan.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != _PLAN_SHA:
        raise ValueError("Plan changed")
    plan = json.loads(raw)
    caps = driver.capabilities

    def capability(name):
        return caps.get("appium:" + name, caps.get(name))

    owner = plan["package"]
    if (not re.fullmatch(r"emulator-\d{4}", fixture_serial)
            or not 5586 <= int(fixture_serial[9:]) <= 5680 or int(fixture_serial[9:]) % 2
            or not 18000 <= private_adb_port < 31000 or capability("adbPort") != private_adb_port
            or capability("udid") != fixture_serial or capability("appPackage") != owner
            or str(capability("automationName")).lower() != "uiautomator2"
            or installed_sha256 != plan["sha256"]):
        raise ValueError("A dedicated matching fixture is required")
    for number, step in enumerate(plan["steps"], 1):
        for attempt in range(5):
            if driver.current_package != owner:
                raise AssertionError("Unexpected foreground application")
            nodes = driver.find_elements("id", owner + ":id/" + step["id"])
            if (len(nodes) == 1 and nodes[0].get_attribute("package") == owner
                    and _match(nodes[0], step["action"], step)):
                if step["action"] == "activate":
                    if driver.current_package != owner:
                        raise AssertionError("Unexpected foreground application")
                    nodes[0].click()
                break
            if attempt < 4:
                time.sleep(0.4)
        else:
            raise AssertionError(f"UI step {number} failed")
    return len(plan["steps"])
