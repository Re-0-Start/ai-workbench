"""Pure, offline quality policy. Usable without the capsule, database or third-party dependencies."""

from __future__ import annotations
import math
import re

PRIORITY = ("quality", "quota", "elapsed_ms", "tools", "complexity")
RULE = "先预测成品、改进空间与验收办法。质量最高且同等可交付时，依次节省额度、时间、工具和步骤。"
_KINDS = {
    "general": (
        "满足全部交付要求，未验证部分保留待核标记。",
        "复用已有证据与可编辑原件，先处理最影响质量的缺口。",
        "按要求逐项核对最终结果。",
    ),
    "planning": (
        "给出可执行、可核验的最优可行路径。",
        "先复用当前契约与实测记录，仅对会改变选择的未知项补证。",
        "核对同一目标、验收条件和优先级，未知成本不按零计算。",
    ),
    "workflow": (
        "保留全部必需产物、约束和检查。",
        "合并可证明相同的只读计算，减少重复转换。",
        "对照每步产物和最终验收条件，未执行步骤不能记为通过。",
    ),
    "skill": (
        "按技能的交付契约完成任务。",
        "只加载相关说明、样例和已验证方案。",
        "核对真实产物、命令结果和该技能的验收条件。",
    ),
    "automation": (
        "按授权范围完成指定动作并保留证据。",
        "先核对依赖，能复用就避免相同副作用或重复重试。",
        "确认完成状态、输出与失败项，区分模拟和实际执行。",
    ),
    "research": (
        "提供可追溯、符合时效要求的证据。",
        "优先一手来源，去重后只补查实质缺口。",
        "核对来源、时间、覆盖范围和不一致之处。",
    ),
    "api": (
        "用一次结构化请求获得足够的可核验信息。",
        "只返回必要字段，同时保留核验和回读途径。",
        "检查请求范围、结果字段、错误和实际产物。",
    ),
    "coding": (
        "在保留已有行为的前提下满足任务。",
        "复用已有接口，优先最小可测试改动。",
        "复现原问题，验证修复并做相关回归。",
    ),
    "media": (
        "保留要求的清晰度、色彩、时序与内容。",
        "复用无损中间件，避免多次有损编码。",
        "解码交付件，核对尺寸、帧数、声音和观感。",
    ),
    "cad": (
        "保证单位、尺寸、视图及几何覆盖范围准确。",
        "优先核对原始矢量或实体，避免栅格化造成信息损失。",
        "回读几何、标注与单位，列明未解析项。",
    ),
    "validation": (
        "核对任务的关键验收项并保留可复查证据。",
        "针对变化优先验证易错边界，复用可信基线。",
        "逐项核对反例和通过条件，不把跳过当通过。",
    ),
    "setup": (
        "提供版本可确认、能实际调用的环境。",
        "优先检查已有组件和固定摘要，缺失时才补齐。",
        "核对来源、版本、摘要并做最小可运行验证。",
    ),
    "review": (
        "同目标、同输入、同验收标准的结果可比。",
        "排除不满足要求的候选，复用有效的同版人工判断。",
        "保持盲评独立，未收到真实反馈时保留未定状态。",
    ),
}


def brief(kind: str = "general", steps: int = 1, tools: int | None = None) -> dict:
    goal, improve, check = _KINDS.get(kind, _KINDS["general"])
    return {
        "priority": list(PRIORITY),
        "forecast": goal,
        "improve": improve,
        "check": check,
        "cost": {"host_tokens": None, "steps": steps, "tools": tools},
    }


KINDS = tuple(_KINDS)


def _number(n, limit=10**15, whole=False):
    return type(n) in ((int,) if whole else (int, float)) and 0 <= n <= limit and math.isfinite(n)


def select(candidates, minimum_quality=0):
    """Advisory ranking of comparable estimates. Approval and evidence of actual quality are separate."""
    if (
        not isinstance(candidates, list)
        or not 1 <= len(candidates) <= 32
        or not _number(minimum_quality, 100)
    ):
        raise ValueError("请提供 1 至 32 个同目标方案，质量下限为 0 至 100。")
    seen = set()
    rejected = {}
    valid = []
    for row in candidates:
        if not isinstance(row, dict) or set(row) - {"id", "meets", *PRIORITY}:
            raise ValueError("方案字段不符合约定。")
        key = row.get("id")
        if (
            not isinstance(key, str)
            or not re.fullmatch(r"[A-Za-z0-9_\u3400-\u9fff][A-Za-z0-9_\u3400-\u9fff-]{0,39}", key)
            or key in seen
        ):
            raise ValueError("方案需要唯一的简短编号。")
        seen.add(key)
        if type(row.get("meets")) is not bool:
            raise ValueError("用布尔值 meets 明确是否满足全部硬性要求。")
        for k in PRIORITY:
            if row.get(k) is not None and not _number(
                row[k], 100 if k == "quality" else 10**15, k == "tools"
            ):
                raise ValueError("各项应提供合法的非负有限数值，质量 0 到 100。未知用 null。")
        if not row["meets"]:
            rejected[key] = "requirements"
        elif row.get("quality") is None:
            rejected[key] = "unknown_quality"
        elif row["quality"] < minimum_quality:
            rejected[key] = "below_floor"
        else:
            valid.append(row)
    result = {
        "selected": None,
        "basis": "no_qualified_route",
        "highest_quality": None,
        "unknown": [],
        "rejected": rejected,
        "priority": list(PRIORITY),
        "executed": False,
        "evidence": "caller_estimates",
    }
    if not valid:
        return result
    result["highest_quality"] = max(r["quality"] for r in valid)
    if len(valid) == 1:
        result.update(selected=valid[0]["id"], basis="only_qualified")
        return result
    for field in PRIORITY:
        values = [r.get(field) for r in valid]
        if None in values:
            result["unknown"].append(field)
            if all(v is None for v in values):
                continue
            result.update(basis="unknown_" + field, tied=[r["id"] for r in valid])
            return result
        target = (max if field == "quality" else min)(values)
        for row in valid:
            if row[field] != target:
                rejected[row["id"]] = field
        valid = [r for r in valid if r[field] == target]
        if len(valid) == 1:
            result.update(selected=valid[0]["id"], basis=field)
            return result
    result.update(basis="equivalent", tied=[r["id"] for r in valid])
    return result
