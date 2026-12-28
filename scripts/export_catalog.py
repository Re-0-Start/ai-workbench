"""Export an offline, host-agnostic capability catalog and a small Chinese function list."""

from pathlib import Path
import sys, json, collections, re

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT))
from wb import bootstrap

bootstrap()
from aiwb.base import input_schema, save, atomic, VERSION, read_json, validate
from aiwb.catalog import registry, scopes
from aiwb.engine import effective
from aiwb.policy import PRIORITY, RULE, KINDS, brief
from aiwb.criteria import criteria

GROUPS = {
    "androidlab": "Android 隔离测试",
    "gamebridge": "游戏引擎项目交换",
    "comfy": "本地图像工作流编排",
    "video": "视频剪辑、合成与母版导出",
    "post": "字幕、章节与时间线交换",
    "sound": "声音编辑与响度控制",
    "speech": "配音与语音转字幕",
    "music": "配乐、拟音与 MIDI",
    "animation": "二维动画与分镜",
    "vfx": "光效、粒子与调色",
    "visual": "图像处理与合成",
    "design": "矢量描摹、图标与配色",
    "botany": "植物插画与印花",
    "blender": "三维建模、渲染和转换",
    "desktop": "创作软件与文件交换",
    "game": "游戏、图集与关卡",
    "three": "WebGL、立体展示与转台",
    "cad": "CAD 图纸与数控离线检查",
    "freecad": "参数化实体与 STEP",
    "appqa": "应用包、界面回归与组件测试",
    "nativeqa": "原生界面与测试模板",
    "webqa": "网页交互与无障碍检查",
    "quality": "代码检查与格式化",
    "defense": "依赖、二进制元数据与防御性检查",
    "ocr": "中英文图片识别与可检索 PDF",
    "office": "文档、报表与数据表",
    "textdata": "条码、文字与结构化数据",
    "diagram": "图解和流程图",
    "search": "实时检索与本地索引",
    "frontier": "论文启发的小型实验",
    "prompt": "跨模型提示与对照评估",
}


def cell(s):
    return re.sub(r"\s+", " ", str(s)).strip().replace("|", "／")


def main():
    ops, errors = registry()
    if errors:
        raise SystemExit(str(errors))
    products = read_json(ROOT / "catalog/products.json")
    rank = read_json(ROOT / "catalog/rankings/github.json")
    related = collections.defaultdict(list)
    for product in products["products"]:
        for f in product["features"]:
            for op in f["ops"]:
                related[op].append({"product": product["id"], "mode": f["mode"], "task": f["task"]})
    if set(ops) != related.keys():
        raise SystemExit("unmapped " + str(set(ops) ^ related.keys()))
    idx = {}
    groups = collections.defaultdict(list)
    for name, (spec, mod) in ops.items():
        validate(effective(spec, spec["example"]), input_schema(spec))
        pack = mod.__name__.split(".")[-1]
        doc = "docs/" + pack + ".md"
        assert (ROOT / doc).is_file(), doc
        groups[pack].append(name)
        idx[name] = {
            "name": name,
            "quality": criteria(name, spec, {}),
            "pack": pack,
            "documentation": doc,
            "summary": spec["summary"],
            "engine": spec["engine"],
            "tags": spec["tags"],
            "scope": scopes(spec),
            "requires": spec.get("requires", []),
            "inputSchema": input_schema(spec),
            "outputs": spec["outputs"],
            "example": spec["example"],
            "productLinks": related[name],
        }
    assert not set(groups) - set(GROUPS)
    save(
        ROOT / "catalog/quality-policy.json",
        {"rule": RULE, "priority": list(PRIORITY), "plans": {k: brief(k) for k in KINDS}},
    )
    save(
        ROOT / "catalog/operations.json",
        {
            "schema": "aiwb.op/1",
            "quality_policy": {
                "priority": list(PRIORITY),
                "rule": RULE,
                "preview": "wb.py plan ID --params FILE",
                "guide": "docs/quality-first.md",
            },
            "version": VERSION,
            "count": len(idx),
            "encoding": "UTF-8",
            "registry": idx,
            "application": "wb.py run ID --params FILE --workspace PROJECT",
            "verifyAvailability": "wb.py doctor",
            "assurance": "Registered operation. Use doctor and a fixture to check runtime availability.",
        },
    )
    summary = {
        "version": VERSION,
        "operations": len(idx),
        "packs": len(groups),
        "per_pack": {k: len(groups[k]) for k in GROUPS if k in groups},
        "products": products["summary"],
        "github_categories": len(rank["categories"]),
        "github_positions": sum(len(c["items"]) for c in rank["categories"]),
        "github_repositories": len(set(r["full_name"] for c in rank["categories"] for r in c["items"])),
        "github_snapshot": rank["generated_at"],
        "wheels": len(read_json(ROOT / "catalog/wheels.lock.json")["packages"]),
        "prompts": len(read_json(ROOT / "resources/prompt/profiles.json")),
    }
    save(ROOT / "catalog/summary.json", summary)
    lines = [
        "# AI 工作台功能清单",
        "",
        "[质量预测、改进和成本取舍](quality-first.md)适用于全部登记操作。运行前先核对交付物与质量，达到同等最高质量后再节省额度、时间和工具。",
        "",
        f"共 **{len(groups)} 个模块包，{len(idx)} 个操作**。在当前机器运行 "
        + chr(96)
        + "wb.cmd doctor"
        + chr(96)
        + " 可查看依赖是否齐备。",
        "",
        "[完整输入与输出 JSON](../catalog/operations.json) · [原软件对照表](products.md) · [分组星标榜](rankings.md) · [调用说明](../START.md)",
        "",
        "“本地”可在工作目录内读取指定输入并另存结果。“联网”只提交明确的公开查询。“可信”用于经授权的项目测试或生成测试代码。依赖列中的 py、tool、js 和 resource 分别表示 Python 库、外部程序、JavaScript 库和内置资源。",
        "",
        "| 领域 | 操作数 | 使用说明 |",
        "|---|---:|---|",
    ]
    for k, title in GROUPS.items():
        if k not in groups:
            continue
        lines.append(f"| [{title}](#{k}) | {len(groups[k])} | [{k}.md]({k}.md) |")
    for k, title in GROUPS.items():
        if k not in groups:
            continue
        lines += [
            "",
            f'<a id="{k}"></a>',
            f"## {title}",
            "",
            "| 操作 | 用途 | 引擎 | 运行范围 |",
            "|---|---|---|---|",
        ]
        for name in groups[k]:
            s = idx[name]
            label = "、".join({"network": "联网", "trusted": "可信"}[q] for q in s["scope"]) or "本地"
            lines.append(
                "| "
                + chr(96)
                + name
                + chr(96)
                + " | "
                + cell(s["summary"].split(" / ")[0])
                + " | "
                + cell(s["engine"])
                + " | "
                + label
                + " |"
            )
    atomic(ROOT / "docs/operations.md", "\n".join(lines) + "\n")
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
