# 流程图、思维导图与路径检查

从含 `wb.cmd` 的目录运行。输入是 UTF-8 JSON，所有图形均在本机生成。下方的交付示例包含三项并行任务和一个修订回路，另有一张用深色主题绘制的双侧思维导图。

```powershell
.\wb.cmd flow examples/diagram/workbench.json
```

![新品发布的内容交付流程](../examples/diagram/delivery.png)

[流程图 SVG](../examples/diagram/delivery.svg) · [Excalidraw 源文件](../examples/diagram/delivery.excalidraw) · [Mermaid 源文件](../examples/diagram/delivery.mmd) · [两张图的工作流参数](../examples/diagram/workbench.json)

![创作任务分工](../examples/diagram/studio.png)

[思维导图 SVG](../examples/diagram/studio.svg) · [Excalidraw 源文件](../examples/diagram/studio.excalidraw) · [Mermaid 源文件](../examples/diagram/studio.mmd)

示例工作流设有 `png=true`，会使用已配置的 Inkscape。只需要矢量图和可编辑源文件时，省略 `png` 即可。每次运行会生成独立结果目录。

## 先检查流程，再画图

以下两条命令共用[一份带有故意遗漏的剪辑流程](../examples/diagram/review.json)，均可在没有 Inkscape 的环境下执行。

```powershell
.\wb.cmd run diagram.analyze --params examples/diagram/review.json
.\wb.cmd run diagram.flowchart --params examples/diagram/review.json
```

检查结果会指出 `archive` 没有接入流程，从 `hold` 无法回到交付路径，`edit` 和 `check` 之间存在返工回路。若归档才算完成，可以增加从 `export` 到 `archive` 的连线，将 `goal` 改成 `archive`，再为 `hold` 补上取得授权后的去向。

| 返回字段 | 如何解读 |
| --- | --- |
| `entry`、`goals` | 可显式传入一个起点 `entry` 和一个目标 `goal`。默认按输入顺序选择首个 start 节点，其次选首个零入度节点，最后选首节点。默认目标是所有 end 节点，未指定 end 时取所有零出度节点 |
| `sources`、`sinks`、`isolated` | 分别列出零入度、零出度、无任何连线的节点 |
| `unreachable` | 从起点沿箭头无法访问的节点 |
| `cannot_finish` | 沿箭头无法抵达任一目标的所有节点，包括不可达的节点。若图中没有目标，此项包含全部节点 |
| `cycle_groups` | 每组是含环的强连通分量，包含单节点自环。返工循环可能符合预期，可与 `cannot_finish` 交叉检查 |
| `shortest_path` | 到最近目标的一条最少边数路径，含起点和目标。无路径时返回空数组 |
| `topological_order` | 无环图的一种拓扑序。存在回路时返回空数组 |

`diagram.analyze` 同时返回 `report` 文件。两种绘图操作都在结果的 `analysis` 中提供相同的图分析。路径按无权有向图计算，边上的文字只用于显示。分支条件、权限判断与并发任务耗时需另外验证。

## 指定流程图的内容与样式

`diagram.flowchart` 需要 `nodes` 数组，可选 `edges`。节点最多 96 个，边最多 180 条。每个节点的 `id` 唯一，允许中文、英文字母、数字和下划线，首字符以后还可用点或短横线。标签支持中英文混排、手工换行和自动折行。每个节点的 `label` 最长 96 字，补充文字 `detail` 最长 144 字。

| 参数 | 取值与默认行为 |
| --- | --- |
| 节点 `shape` | `process` 普通步骤、`decision` 判断、`start` 起点、`end` 终点。默认 `process` |
| 节点 `tone` | `ink`、`teal`、`blue`、`amber`、`plum`、`coral`、`green`。缺省时按形状选择 |
| 节点 `icon` | `file`、`search`、`layers`、`edit`、`box`、`eye`、`chart`、`check`、`play`、`folder`、`spark`、`code`。内置图标用于 SVG 与 PNG |
| 边 | `from`、`to` 指向已有节点。可选 `label` 最长 36 字，同向平行边需有不同标签。`dashed` 指定是否使用虚线，默认仅返回边使用虚线 |
| `direction` | 默认 `LR` 从左到右，或 `TB` 从上到下 |
| 两种绘图通用参数 | `title` 标题、`subtitle` 说明、`kicker` 栏目名均可省略。`theme` 可选 `paper`、`midnight`、`mono`，默认 `paper` |
| PNG 输出 | `png` 默认关闭，开启后使用 Inkscape。`long_edge` 指定长边 320 至 4096 像素，默认 2048，短边等比例缩放 |

排版先识别返回边，在其余有向边上分层，再按相邻层节点的重心调整顺序。连线在层间分配轨道，跨层线、返回线及额外平行线走外侧。标签与其他连线相交时，会尝试移动到同一条线上附近的空位。节点尺寸和层间距随内容变化。

## 用大纲生成思维导图

`diagram.mindmap` 的 `outline` 每行写一个主题。只允许一个根，每层使用两个空格或一个制表符缩进，空行会跳过。最多 96 个主题，每个主题最多 96 字，根下最多 24 层。默认 `balanced` 依据各主分支所需高度分配左右两侧，`left` 或 `right` 将全部分支放在一侧。

```json
{
  "title": "项目复盘",
  "direction": "balanced",
  "outline": "版本复盘\n  保留\n    交付清单\n    组件库\n  改进\n    缩短预览时间\n    补齐测试"
}
```

## 编辑、导出与版面检查

| 结果 | 用途 |
| --- | --- |
| `svg` | 独立矢量图，文字保持可编辑。程序用固定元素和属性生成 XML，将输入文字写入文本节点，图中不嵌入脚本、外部资源或用户提供的 XML |
| `excalidraw` | 原生图形、绑定文字和连接线，可在画布内单独修改。遵循 [Excalidraw 文件格式](https://docs.excalidraw.com/docs/codebase/json-schema)与[元素绑定定义](https://github.com/excalidraw/excalidraw/blob/master/packages/element/src/types.ts)。画布中的步骤文字和补充文字合并，思维导图曲线用采样折线近似 |
| `mermaid` | 可编辑的[流程图语法](https://mermaid.js.org/syntax/flowchart.html)或[思维导图语法](https://mermaid.js.org/syntax/mindmap.html)。生成内部编号并对特殊字符编码，保留节点与连接关系。排版与主题由 Mermaid 阅读器处理 |
| `layout` | JSON 布局。节点和标签的坐标是左上角，流程图的 `points` 为折线顶点，思维导图的四个点依次为起点、两个三次贝塞尔控制点与终点 |
| `quality` | `node_overlaps` 统计节点重叠，`label_overlaps` 统计标签与节点或其他标签重叠，`route_node_hits` 统计路径穿过无关节点，`label_route_hits` 统计标签遮挡其他连线，`crossings` 统计正交直线段的内部交叉 |
| `png`、`png_size` | 仅在请求 PNG 时返回。使用 [Inkscape 命令行导出](https://wiki.inkscape.org/wiki/Using_the_Command_Line)和[临时用户配置目录](https://wiki.inkscape.org/wiki/Environment_variables)，导出后检查 PNG 文件头与像素尺寸 |

版面检查基于布局坐标。流程图按圆角处理前的线段计算，思维导图用分支曲线外接框检查节点遮挡。密集网络仍可能有交叉或标签压线，可切换方向、缩短边标签或拆分子流程。文字宽度按 Unicode 字符估算，实际字体由查看器选择。建议在目标设备上检查中文字体、换行和可读性。

如需印刷 PDF，可在工作流的绘图步骤后追加以下步骤，引用示例中的 `delivery`。该操作还需 [Inkscape 模块](desktop.md) 配置就绪，`outline_text` 会将 PDF 内的文字转为路径。

```json
{
  "id": "print",
  "op": "inkscape.export",
  "params": {"src": "$delivery.svg", "format": "pdf", "outline_text": true}
}
```
