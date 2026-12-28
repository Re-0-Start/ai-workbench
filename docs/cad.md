# 电子面板设计、图纸检查与离线路径分析

五项操作都在本地运行。设计和 DXF 检查使用工作台内置的 ezdxf 与 NumPy。STL 检查、路径分析和文本诊断只用 Python 标准库。无需启动桌面 CAD 软件，不连接设备，也不生成机床指令。

## 生成电子设备面板

可以把这段需求直接交给 AI。

> 用 `cad.panel` 画一块宽 116、高 72、厚 2、外角半径 8 的电子面板，单位为毫米。四个直径 4 的圆孔距相邻两边各 10，面板中心留一个直径 26 的圆孔。交付带尺寸的预览、DXF 和 STL，再用 `cad.dxf_inspect` 和 `cad.stl_inspect` 分别检查图层、孔数、网格闭合情况及体积偏差。

把[面板参数](../examples/cad/panel.json)交给 `cad.panel` 可以复现下图。每次运行返回的 `dxf`、`stl`、`svg` 和 `report` 分别是文件路径。向下游检查操作传递实际返回的路径作为 `src`。也可以把 [CAD 样例目录](../examples/cad/)作为输入工作区，直接使用目录中的样本文件。

![电子面板正视尺寸图和圆孔坐标表](../examples/cad/out/panel.png)

| 文件 | 样例中可核对的结果 |
| --- | --- |
| [DXF 图纸](../examples/cad/out/panel.dxf) | 外轮廓层 `OUTLINE` 有 4 条直线和 4 段圆弧，孔层 `HOLES` 有 5 个圆 |
| [SVG 标注图](../examples/cad/out/panel.svg) | 宽高、厚度、圆角及每个孔的中心坐标和直径 |
| [STL 模型](../examples/cad/out/panel.stl) | 3,496 个三角面，开边数为 0，欧拉示性数为 −8 |
| [计算报告](../examples/cad/out/panel.json) | 净面积约 7,715.87 mm²，解析体积约 15,431.73 mm³，网格体积相对误差约 0.00352% |

面板以外接矩形左下角为原点，X 向右、Y 向上，实体从 Z = 0 延伸至指定厚度。宽和高均为 1 至 5,000 mm，厚度为 0.1 至 500 mm。四个外角共用 `radius_mm`，省略即为直角，最大可达短边的一半。最多接受 20 个圆形通孔，每个孔用 `x_mm`、`y_mm`、`diameter_mm` 表示。几何检查会拒绝孔重叠、相切、侵入圆角或间距低于网格分辨率的输入。

`area_mm2` 是扣除圆角和通孔后的单面面积。`perimeter_mm` 包括外轮廓和全部孔周长。`minimum_gap_mm` 是孔与外轮廓或其他孔之间的最小净距。网格从每个四分之一圆 24 段开始采样，截面网格沿 X 轴共用顶点。程序回读单精度 STL 记录并检查边、绕向、欧拉示性数与解析体积。若有必要，会细化网格。达到三角面或细分上限后，若相对体积误差仍大于 0.2%，操作会报错。该阈值只用于比较总体积。

## 检查已有图纸或模型

| 操作 | 输入范围 | 如何读结果 |
| --- | --- | --- |
| `cad.dxf_inspect` | 文本 DXF，最多 8 MiB、40 万行、5 万个模型空间图元 | `entities` 和 `layers` 统计全部模型空间图元。`length` 和 `bounds` 只涵盖解析成功的几何，保留原图单位。先看 `unit`、`geometry_complete` 和 `skipped` |
| `cad.stl_inspect` | 二进制或单个 ASCII solid，最多 24 MiB、20 万个三角面 | 坐标按毫米解读。`boundary_edges`、`nonmanifold_edges`、`orientation_conflicts` 和 `degenerate_faces` 分别报告开边、多面共边、绕向冲突和退化面。检查未通过时，体积字段为 `null` |

DXF 统计覆盖 `LINE`，以及法向为 +Z 的 `CIRCLE`、`ARC` 和 `LWPOLYLINE`。圆弧范围包含弧段经过的坐标极值点。多段线按中心线计算，图块和外部参照不展开。缺失单位声明时返回 `unitless`。单位编码见 [Autodesk 的 DXF HEADER 说明](https://help.autodesk.com/cloudhelp/2026/ENU/AutoCAD-DXF/files/GUID-A85E8E67-27CD-4C59-BE61-4DC9FADBE74A.htm)，圆弧方向和多段线凸度分别参考 [ezdxf ARC](https://ezdxf.readthedocs.io/en/stable/dxfentities/arc.html) 与 [ezdxf LWPOLYLINE](https://ezdxf.readthedocs.io/en/stable/dxfentities/lwpolyline.html)。

STL 检查用完全相同的顶点坐标匹配共边，按三角形顶点顺序计算有向体积。相邻面顶点微小错位可能形成开边。`closed_oriented` 仅反映边配对、绕向、退化面和非零有向体积检查，不检查自相交或嵌套壳体。文件记录与顶点顺序参考美国国会图书馆的 [STL 格式概述](https://www.loc.gov/preservation/digital/formats/fdd/fdd000504.shtml)及[二进制 STL 结构](https://www.loc.gov/preservation/digital/formats/fdd/fdd000505.shtml)。

## 检查一条三维折线

将[路径参数](../examples/cad/path.json)交给 `cam.path_report`。示例共有 8 段，闭合后长 114 mm。按示例假设的匀速计算，全程 60 秒。参考范围的 Z 上界为 3 mm，索引 3、4、5、6 的点超过该范围。按每一段与三维参考框的交点分段计算，外部部分合计 54.4 mm，约 28.63 秒。可以对照[数值报告](../examples/cad/out/path.json)和[矢量图](../examples/cad/out/path.svg)。

![折线 XY 投影与沿累计路径距离的 Z 高度图](../examples/cad/out/path.png)

- `points_mm` 接受 2 至 5,000 个 XYZ 三元组。`closed` 为真时，若首末点不同会补一条回到起点的线段。
- `envelope_mm` 使用包含边界的 XYZ 最小值和最大值。`outside_indices` 从 0 开始计数。省略参考框时 `outside_length_mm` 为 `null`。
- `speed_mm_min` 仅用于理想匀速估计，省略时耗时返回 `null`。模型未计入加减速、停顿、材料、碰撞或设备行为。

## 只读文本诊断

`cam.gcode_lint` 读取本地 UTF-8 的 `.nc`、`.ngc`、`.tap`、`.gcode` 或 `.txt` 文件，上限为 2 MiB、3 万行、每行 2,048 字符。输出只有 JSON。用[故意缺少右括号的注释样本](../examples/cad/review.txt)试用时，应在[诊断报告](../examples/cad/out/lint.json)中看到第 2 行的 `comment` 错误。

分析器只识别有限的模态、单位、绝对与增量坐标、直线、XY 平面的增量圆心弧及独立结束标记。几何起点 `start_mm` 默认为原点。速率按每分钟解释，弧线长度包含 Z 的线性变化。实现语义参考 [LinuxCNC 的 G 代码说明](https://linuxcnc.org/docs/stable/html/gcode/g-code.html)。

遇到不支持的语句、缺失的必要模态、表达式、宏、偏置或歧义时，分析在该行停止。`prefix_length_mm` 和 `prefix_bounds_mm` 只描述此前已识别的部分。`known_feed_time_s` 只累计已知速率的理论耗时。存在未知速率的快速移动或诊断未完成时，`duration_s` 返回 `null`。`complete` 仅说明输入能否由该语法子集读完，无法据此判断控制器兼容性。
