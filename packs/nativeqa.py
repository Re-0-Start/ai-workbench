"""Offline contracts for recorded native screens and reviewable, scoped UI test sources."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import io
import json
import re
import xml.etree.ElementTree as ET

__all__ = ["SPECS", "run"]

_FILE = {"type": "string", "format": "file", "description": "自有应用在测试环境中导出的界面树 XML"}
_PLATFORM = {"type": "string", "enum": ["android", "ios", "windows"]}
_DOTTED = r"[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+"
_NAME = r"[A-Za-z_][A-Za-z0-9_.-]{0,95}"
_PACKAGE = {"type": "string", "maxLength": 200, "pattern": "^" + _DOTTED + "$",
            "description": "Android applicationId。混合包记录和生成 Android 测试时必填"}
_ID = {"type": "string", "pattern": "^" + _NAME + "$",
       "description": "Android 资源短名、iOS identifier/name 或 Windows AutomationId。区分大小写"}
_ACTIONS = ["present", "absent", "visible", "enabled", "disabled", "checked", "unchecked", "activate"]
_STEPS = {
    "type": "array", "minItems": 1, "maxItems": 64,
    "items": {"type": "object", "required": ["id", "action"], "additionalProperties": False,
              "properties": {"id": _ID, "action": {"type": "string", "enum": _ACTIONS}}},
    "description": "按序断言，activate 后必须有下一页的状态断言。回放时只核对记录",
}
_SAMPLE = [{"id": "open", "action": "activate"}, {"id": "notify", "action": "checked"}]
_OUT = ["report", "platform", "verdict", "executed"]
SPECS = {
    "nativeqa.audit": {
        "summary": "检查原生界面树的无障碍标签、控件定位和触控尺寸 / native accessibility audit",
        "engine": "defusedxml", "tags": ["手机测试", "桌面软件测试", "Android", "iOS", "Windows", "UIA", "无障碍", "Appium"],
        "inputs": {"platform": _PLATFORM, "src": _FILE, "package": _PACKAGE,
                   "scale": {"type": "number", "minimum": 0.25, "maximum": 16,
                             "description": "每逻辑单位对应的像素数，Android 取 density，Windows 取缩放倍数，iOS 固定 1"},
                   "min_target": {"type": "number", "minimum": 1, "maximum": 256,
                                  "description": "触控区域每边参考值，默认 Android 48 dp、iOS 44 pt、Windows 40 DIP"}},
        "required": ["platform", "src"], "outputs": _OUT + ["counts", "findings", "unit"],
        "requires": ["py:defusedxml"], "example": {"platform": "android", "src": "before.xml", "scale": 2},
    },
    "nativeqa.replay": {
        "summary": "离线核对原生应用多步界面状态并导出 JUnit / native UI snapshot assertions",
        "engine": "defusedxml + JUnit", "tags": ["回归测试", "手机应用", "安卓", "iOS", "Windows", "UI Automation", "UIAutomator"],
        "inputs": {"platform": _PLATFORM, "package": _PACKAGE, "steps": _STEPS,
                   "snapshots": {"type": "array", "items": _FILE, "minItems": 1, "maxItems": 16,
                                 "description": "首屏和每次 activate 之后的界面树，按时间顺序"}},
        "required": ["platform", "snapshots", "steps"],
        "outputs": _OUT + ["counts", "results", "junit"], "requires": ["py:defusedxml"],
        "example": {"platform": "android", "snapshots": ["before.xml", "after.xml"], "steps": _SAMPLE},
    },
    "nativeqa.harness": {
        "summary": "仅生成隔离环境用的安卓或 Windows 原生测试源码 / AndroidX or WPF test harness",
        "engine": "AndroidX ActivityScenario / WPF UI Automation peers",
        "tags": ["安卓", "桌面软件", "模拟器", "自动化测试", "Java", "C#", "单元测试", "Windows", "Android"],
        "inputs": {"platform": {"type": "string", "enum": ["android", "windows"]},
                   "steps": _STEPS, "package": _PACKAGE,
                   "activity": {**_PACKAGE, "description": "Android 必填，待测应用内 Activity 完整类名"},
                   "root_id": {**_ID, "description": "Windows 必填，离屏 WPF 测试控件根元素的 AutomationId"}},
        "required": ["platform", "steps"], "outputs": _OUT + ["source", "step_count", "review"],
        "trusted_input": True, "requires": [],
        "example": {"platform": "android", "package": "dev.example.demo",
                    "activity": "dev.example.demo.MainActivity", "steps": _SAMPLE},
    },
}

_UNITS = {"android": ("dp", 48), "ios": ("pt", 44), "windows": ("DIP", 40)}
_ROLES = {
    "android": {"Button", "ImageButton", "EditText", "CheckBox", "Switch", "RadioButton", "Spinner",
                "ToggleButton", "SeekBar", "AutoCompleteTextView"},
    "ios": {"Button", "Switch", "TextField", "SecureTextField", "Slider", "Link", "SearchField",
            "Stepper", "PickerWheel", "TextView", "MenuItem", "Toggle", "CheckBox"},
    "windows": {"Button", "CheckBox", "RadioButton", "Hyperlink", "Edit", "ComboBox", "MenuItem",
                "TabItem", "Slider", "SplitButton", "Spinner", "ToggleButton"},
}
_ACTIONS_ZH = {
    "no_controls": "核对导出范围和控件角色，当前记录缺少可检查的交互控件。",
    "missing_label": "检查读屏名称、关联标签及分组语义，避免把输入值当作名称。",
    "missing_id": "为测试目标配置稳定的资源 ID 或自动化标识。",
    "ambiguous_id": "同一标识命中多个节点，请缩小导出范围或提供唯一标识。",
    "missing_scale": "按采集设备的像素与逻辑单位之比传入 scale 后再检查触控尺寸。",
    "missing_bounds": "导出有效宽高或边界矩形，确认控件具有布局空间。",
    "small_target": "检查实际命中区域、触摸代理和控件间距，必要时增加内边距。",
    "not_found": "检查定位标识、页面及加载状态。",
    "unexpected_node": "预期移除的节点仍存在，隐藏仅改变可见性。",
    "unknown_state": "此次导出缺少所需的有效状态属性，请补充记录。",
    "state_mismatch": "记录与预期状态不同，请按快照和步骤序号复核。",
}


@dataclass(slots=True)
class _Node:
    index: int
    role: str
    key: str
    control: bool
    labeled: bool
    size: tuple | None
    visible: bool | None
    enabled: bool | None
    checked: bool | None
    actionable: bool | None


def _flag(raw):
    return {"true": True, "false": False, "1": True, "0": False}.get((raw or "").strip().lower())


def _size(attrs):
    raw = attrs.get("bounds") or attrs.get("BoundingRectangle", "")
    pair = re.fullmatch(r"\[(-?\d{1,7}),(-?\d{1,7})\]\[(-?\d{1,7}),(-?\d{1,7})\]", raw)
    if pair:
        x, y, right, bottom = map(int, pair.groups())
        return right-x, bottom-y
    number = r"-?\d{1,7}(?:\.\d{1,12})?"
    w, h = attrs.get("width", attrs.get("Width")), attrs.get("height", attrs.get("Height"))
    if not w or not h:
        named = re.fullmatch(rf"Left:\s*{number}\s+Top:\s*{number}\s+Width:\s*({number})\s+Height:\s*({number})", raw)
        if named:
            return float(named[1]), float(named[2])
        parts = raw.split(",", 4)
        if len(parts) != 4:
            return None
        w, h = parts[2:]
    if any(not re.fullmatch(number, s.strip()) for s in (w, h)):
        return None
    return float(w), float(h)


def _node(index, element, platform, owner):
    a = element.attrib
    size = _size(a)
    if platform == "android":
        role = a.get("class", element.tag).rsplit(".", 1)[-1]
        namespace, _, key = a.get("resource-id", "").rpartition(":id/")
        if namespace and namespace != owner:
            key = ""
        editable = role.endswith(("EditText", "AutoCompleteTextView")) or _flag(a.get("password")) or _flag(a.get("editable"))
        label = a.get("content-desc", "").strip() or a.get("hint", "").strip() or (not editable and a.get("text", "").strip())
        visible = _flag(a.get("displayed", a.get("visible-to-user")))
        if visible is None and "displayed" not in a and "visible-to-user" not in a and size:
            # Classic UI Automator dumps store the intersection with the visible screen.
            visible = True if min(size) > 0 else None
        enabled, clickable = _flag(a.get("enabled")), _flag(a.get("clickable"))
        toggle = _flag(a.get("checkable"))
        control = bool(clickable or toggle or editable or _flag(a.get("long-clickable")))
        checked = _flag(a.get("checked")) if toggle or (
            toggle is None and role in ("CheckBox", "RadioButton", "Switch", "ToggleButton")) else None
    elif platform == "ios":
        role = a.get("type", element.tag).removeprefix("XCUIElementType")
        key = a.get("identifier") or a.get("name", "")
        label = a.get("label", "").strip()
        visible, enabled = _flag(a.get("visible")), _flag(a.get("enabled"))
        control = role in _ROLES["ios"]
        clickable = _flag(a["hittable"]) if "hittable" in a else control
        checked = _flag(a.get("value")) if role in ("Switch", "Toggle", "CheckBox") else None
    else:
        role = a.get("ControlType", element.tag).removeprefix("ControlType.")
        key, label = a.get("AutomationId", ""), a.get("Name", "").strip()
        hidden = _flag(a.get("IsOffscreen"))
        visible = None if hidden is None else not hidden
        enabled = _flag(a.get("IsEnabled"))
        invoke, toggle = _flag(a.get("IsInvokePatternAvailable")), _flag(a.get("IsTogglePatternAvailable"))
        control = bool(invoke or toggle)
        clickable = control or (invoke is None and role in ("Button", "Hyperlink", "MenuItem")) or (
            toggle is None and role in ("CheckBox", "ToggleButton"))
        raw = a.get("Toggle.ToggleState", a.get("ToggleState", "")).rsplit(".", 1)[-1].lower()
        checked = {"on": True, "off": False, "0": False, "1": True}.get(raw)
    control |= role in _ROLES[platform]
    # No exported text, editable content, arbitrary class names or UI identifiers in reports.
    return _Node(index, role if role in _ROLES[platform] else "Other", key, control, bool(label),
                 size, visible, enabled, checked, clickable)


def _validate_scope(platform, package):
    if platform not in _UNITS or (package is not None and (
            platform != "android" or not isinstance(package, str) or len(package) > 200 or not re.fullmatch(_DOTTED, package))):
        raise ValueError("请提供正确的平台，package 仅适用于 Android 应用标识")


def _read(path, platform, package):
    from defusedxml import ElementTree as SafeET
    from defusedxml.common import DefusedXmlException

    _validate_scope(platform, package)
    if path.suffix.lower() != ".xml":
        raise ValueError("仅接受原生界面树 XML 文件")
    with path.open("rb") as stream:
        data = stream.read(4*1024**2+1)
    if len(data) > 4*1024**2:
        raise ValueError("每份界面树最多 4 MiB")
    count, stack, rows, packages = 0, [], [], set()
    root = None
    try:
        events = SafeET.iterparse(io.BytesIO(data), events=("start", "end"), forbid_dtd=True,
                                  forbid_entities=True, forbid_external=True)
        for event, element in events:
            if event == "end":
                row = stack.pop()[0]
                # Noninteractive child text may label a clickable Android container.
                parent = stack[-1][0] if stack else None
                if (platform == "android" and parent and row and not row.control
                        and row.visible is not False and row.labeled):
                    parent.labeled = True
                element.clear()
                continue
            count += 1
            if count > 12000 or len(stack) >= 128 or len(element.attrib) > 128:
                raise ValueError("界面树超出限制，最多 12000 个节点、128 层、每个节点 128 个属性")
            tag, a = element.tag, element.attrib
            if count == 1:
                root = tag
            # An unclassified XML wrapper must not reset a hidden ancestor.
            _, owner, hidden = stack[-1] if stack else (None, "", False)
            if platform == "android":
                owner = a.get("package") or owner or a.get("resource-id", "").rpartition(":id/")[0]
                accept = tag != "hierarchy" and (tag == "node" or "class" in a or "." in tag)
                if accept and owner:
                    packages.add(owner)
                accept &= package is None or package == owner
            elif platform == "ios":
                accept = tag.startswith("XCUIElementType") or a.get("type", "").startswith("XCUIElementType")
            else:
                accept = any(k in a for k in ("AutomationId", "ControlType", "IsOffscreen", "IsEnabled"))
            row = _node(count, element, platform, owner) if accept else None
            if row:
                if hidden:
                    row.visible = False
                rows.append(row)
                hidden = row.visible is False
            stack.append((row, owner, hidden))
    except (ET.ParseError, DefusedXmlException, UnicodeError, LookupError) as exc:
        raise ValueError("无效或不安全的 XML。请导出无 DTD 和实体声明的界面树") from exc
    expected_root = ((platform == "android" and root == "hierarchy")
                     or (platform == "ios" and (root == "AppiumAUT" or root.startswith("XCUIElementType")))
                     or (platform == "windows" and root not in ("hierarchy", "AppiumAUT") and not root.startswith("XCUIElementType")))
    if not expected_root or not rows:
        raise ValueError("平台格式不符或指定范围内无节点，请检查 XML、平台和包标识")
    if platform == "android" and package is None and len(packages) > 1:
        raise ValueError("记录含多个 Android 包，请用 package 限定自有应用")
    return rows, package if package else next(iter(packages), "")


def _save(ctx, name, out):
    path = ctx.out("nativeqa-" + name + ".json")
    out["executed"] = False
    path.write_text(json.dumps(out, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf8")
    return {**out, "report": str(path)}


def _audit(p, ctx):
    platform = p["platform"]
    rows, _ = _read(ctx.file(p["src"]), platform, p.get("package"))
    unit, default = _UNITS[platform]
    target = p.get("min_target", default)
    scale = p.get("scale", 1 if platform == "ios" else None)
    if (scale is not None and (type(scale) not in (int, float) or not 0.25 <= scale <= 16)
            or platform == "ios" and scale != 1 or type(target) not in (int, float) or not 1 <= target <= 256):
        raise ValueError("请提供有效的阈值与缩放倍数，iOS 快照应使用点且 scale 固定为 1")
    controls = [r for r in rows if r.control and r.visible is not False]
    keys = Counter(r.key for r in rows if r.key.strip())
    findings = []
    counts = {"nodes": len(rows), "controls": len(controls), "sized": 0, "findings": 0}

    def issue(code, row=None, **extra):
        counts["findings"] += 1
        if len(findings) < 128:
            location = {"node": row.index, "role": row.role} if row else {}
            findings.append({"code": code, **location, **extra, "action": _ACTIONS_ZH[code]})

    if not controls:
        issue("no_controls")
    elif scale is None:
        issue("missing_scale")
    for row in controls:
        if not row.labeled:
            issue("missing_label", row)
        if not row.key.strip():
            issue("missing_id", row)
        elif keys[row.key] > 1:
            issue("ambiguous_id", row)
        if not row.size or min(row.size) <= 0:
            issue("missing_bounds", row)
        elif scale is not None:
            counts["sized"] += 1
            if min(row.size) < scale * target:
                issue("small_target", row, size=[round(d / scale, 3) for d in row.size])
    return _save(ctx, "audit", {"platform": platform, "unit": unit, "min_target": target, "scale": scale,
                                "verdict": "review" if findings else "pass", "counts": counts, "findings": findings})


def _steps(p):
    steps = p.get("steps")
    pattern = r"[A-Za-z_][A-Za-z0-9_]{0,95}" if p["platform"] == "android" else _NAME
    if not isinstance(steps, list) or not 1 <= len(steps) <= 64:
        raise ValueError("请提供 1 至 64 个测试步骤")
    for step in steps:
        if (not isinstance(step, dict) or set(step) != {"id", "action"} or not isinstance(step["id"], str)
                or not re.fullmatch(pattern, step["id"]) or step["action"] not in _ACTIONS):
            raise ValueError("只接受白名单断言及简单控件 ID，Android 使用不含包名前缀的资源短名")
    frames = 1 + sum(s["action"] == "activate" for s in steps)
    if steps[-1]["action"] == "activate" or frames > 16:
        raise ValueError("最多允许 15 次 activate，最后一步必须是状态断言")
    return steps, frames


def _check(rows, action):
    if action == "absent":
        return "unexpected_node" if rows else "ok"
    if len(rows) != 1:
        return "ambiguous_id" if rows else "not_found"
    row = rows[0]
    if action == "present":
        return "ok"
    if action in ("visible", "activate") and row.size is not None and min(row.size) <= 0:
        return "state_mismatch"
    if action == "activate":
        states = [row.visible, row.enabled, row.actionable]
        match = False if False in states else None if None in states else True
    else:
        value = {"visible": row.visible, "enabled": row.enabled, "disabled": row.enabled,
                 "checked": row.checked, "unchecked": row.checked}[action]
        match = None if value is None else value == (action not in ("disabled", "unchecked"))
    return "unknown_state" if match is None else "ok" if match else "state_mismatch"


def _replay(p, ctx):
    steps, frames = _steps(p)
    if len(p["snapshots"]) != frames:
        raise ValueError("快照数量应为 activate 次数加一，包含操作前的首屏")
    platform, package = p["platform"], p.get("package")
    results, identities = [], set()
    number = 0
    for frame, value in enumerate(p["snapshots"], 1):
        rows, identity = _read(ctx.file(value), platform, package)
        identities.add(identity)
        if platform == "android" and len(identities) != 1:
            raise ValueError("Android 快照包标识不一致，请核对来源或传入 package")
        has_ids = any(row.key.strip() for row in rows)
        while number < len(steps):
            step = steps[number]
            number += 1
            matched = [row for row in rows if row.key == step["id"]]
            code = "unknown_state" if step["action"] == "absent" and not has_ids else _check(matched, step["action"])
            result = {"step": number, "snapshot": frame, "assertion": step["action"], "code": code,
                      "matches": len(matched), "passed": code == "ok"}
            if len(matched) == 1:
                result["node"] = matched[0].index
            if code != "ok":
                result["action"] = _ACTIONS_ZH[code]
            results.append(result)
            if step["action"] == "activate":
                break
    failed = sum(not r["passed"] for r in results)
    suite = ET.Element("testsuite", name="nativeqa.recorded." + platform, tests=str(number),
                       failures=str(failed), errors="0", skipped="0")
    for r in results:
        name = "snapshot_{snapshot}_step_{step}_{assertion}".format(**r)
        case = ET.SubElement(suite, "testcase", classname=suite.get("name"), name=name)
        if not r["passed"]:
            ET.SubElement(case, "failure", type=r["code"], message=r["action"])
    junit = ctx.out("nativeqa-recorded.xml")
    ET.ElementTree(suite).write(junit, encoding="utf-8", xml_declaration=True)
    return _save(ctx, "replay", {"platform": platform, "verdict": "fail" if failed else "pass",
                                 "counts": {"total": number, "passed": number-failed, "failed": failed},
                                 "results": results, "junit": str(junit)})


def _harness(p, ctx):
    steps, _ = _steps(p)
    platform = p["platform"]
    _validate_scope(platform, p.get("package"))
    if platform == "android":
        if (set(p) != {"platform", "package", "activity", "steps"} or not p["package"]
                or not isinstance(p["activity"], str) or len(p["activity"]) > 200
                or not re.fullmatch(_DOTTED, p["activity"])):
            raise ValueError("Android 请仅提供 platform、steps、正确的 package 和 activity 完整类名")
        name = "NativeQaTest.java"
        substitutions = {"PACKAGE": p["package"], "ACTIVITY": p["activity"]}
        prefix = ""
        review = "人工审查后仅放入自有应用 androidTest，使用带隔离测试数据的专用模拟器、调试包和 nativeqaDedicated=true。"
    elif platform == "windows":
        if (set(p) != {"platform", "root_id", "steps"} or not isinstance(p["root_id"], str)
                or not re.fullmatch(_NAME, p["root_id"])):
            raise ValueError("Windows 请仅提供 platform、steps 和离屏测试根控件 root_id")
        name = "NativeQaFixture.cs"
        substitutions = {"ROOT": p["root_id"]}
        prefix = "new string[] "
        review = "人工审查后仅在隔离的 WPF 测试进程内，对未连接任何窗口的专用根控件调用 RunAsync。"
    else:
        raise ValueError("仅生成 Android 或 Windows 测试源码")
    substitutions["STEPS"] = ",\n        ".join(
        prefix + '{"' + step["id"] + '", "' + step["action"] + '"}' for step in steps)
    template = (ctx.root / "resources" / "nativeqa" / (name + ".txt")).read_text(encoding="utf8")
    source = re.sub(r"@@([A-Z]+)@@", lambda m: substitutions[m[1]], template)
    dest = ctx.out(name)
    dest.write_text(source, encoding="utf8")
    return _save(ctx, "harness", {"platform": platform, "verdict": "generated", "source": str(dest),
                                  "step_count": len(steps), "review": review})


def run(op: str, p: dict, ctx) -> dict:
    if op == "nativeqa.audit":
        return _audit(p, ctx)
    if op == "nativeqa.replay":
        return _replay(p, ctx)
    if op == "nativeqa.harness":
        return _harness(p, ctx)
    raise ValueError("未知原生测试操作")
