# FreeCAD 实体建模与 STEP 检查

这组工具可以离线生成两种电子产品零件。设计参数都用毫米表示。建模后可以用 FreeCAD 打开原生文档修改尺寸，或将 STEP 实体和 STL 网格交给其他本地工具。

## 先试一次完整流程

> 按照电子盒体样例生成一只带前窗和四个空心板柱的盒体。保留可编辑的 FreeCAD 文档，另导出 STEP 和 STL。重新读取 STEP 检查外形尺寸与体积，再检查 STL 的开边、绕向和网格体积误差。

[三步工作流](../examples/freecad/enclosure-flow.json)可以直接复现这个任务。第一步调用 `freecad.enclosure`，第二步把 `$tray.step` 传给 `freecad.step_inspect`，第三步把 `$tray.stl` 传给 [`cad.stl_inspect`](cad.md)。如果只想看结果，可以打开下表中的示例文件。

| 零件 | 建模参数 | 原生文档 | 实体交换 | 三角网格 | 检查报告 |
| --- | --- | --- | --- | --- | --- |
| 电子盒体 | [JSON](../examples/freecad/enclosure.json) | [FCStd](../examples/freecad/enclosure.FCStd) | [STEP](../examples/freecad/enclosure.step) | [STL](../examples/freecad/enclosure.stl) | [JSON](../examples/freecad/enclosure-report.json) |
| 直角支架 | [JSON](../examples/freecad/support.json) | [FCStd](../examples/freecad/support.FCStd) | [STEP](../examples/freecad/support.step) | [STL](../examples/freecad/support.stl) | [JSON](../examples/freecad/support-report.json) |

## 电子盒体

![电子盒体，前侧居中开窗，内部有四根空心板柱](../examples/freecad/interior.png)

`freecad.enclosure` 生成上方敞开的盒体，外宽、外深和外高分别由 `width_mm`、`depth_mm` 和 `height_mm` 指定，对应 X、Y、Z 轴。底面在 Z = 0，前壁在 Y = 0。`wall_mm` 控制四侧壁厚，`floor_mm` 控制底板厚度。

- 省略 `posts` 就没有板柱。若指定，则按四角对称放置。孔中心到相邻外侧面的距离是 `inset_x_mm` 和 `inset_y_mm`。`outer_mm` 与 `bore_mm` 是外径与内径。`height_mm` 从内底面起算，中心孔止于内底面。
- 省略 `opening` 就保留整面前壁。指定时开窗沿 X 居中，`width_mm` 和 `height_mm` 是净开口尺寸，`sill_mm` 是窗下缘距内底面的高度。
- [正面斜视图](../examples/freecad/enclosure.png)可用于核对前窗。样例的外形尺寸为 110 × 72 × 30 mm，体积约 43,257.98 mm³，STL 含 3,408 个三角面。样例网格与实体的相对体积误差约 0.00206%。

## 直角支架

![两侧各有两个圆孔的直角支架](../examples/freecad/support.png)

`freecad.angle_support` 生成一块水平板和一块竖直板组成的直角支架，`thickness_mm` 控制两侧板厚。省略 `holes` 可得到无孔支架。指定 `diameter_mm` 和 `spacing_mm` 时，两块板各有一对沿 X 对称布置的圆孔。孔心距按同一块板的两个孔心计算，另一方向取两板交叠区域之外的中点。

样例的外形尺寸为 72 × 36 × 48 mm，板厚 4 mm。四个圆孔的直径均为 5 mm，同一侧两孔中心相距 54 mm。模型体积约 22,725.84 mm³，STL 含 1,716 个三角面。

本文的 PNG 预览由工作台的 `blender.render` 读取对应的 STL 后渲染。建模和 STEP 检查可以独立运行，无需 Blender。

## 修改尺寸与复核几何

打开设计操作生成的 FCStd，在模型树选择 `Dimensions`，即可在属性面板的 `Model` 组修改长度。文件内使用 FreeCAD 的原生变量集、表达式和布尔特征。输入中的每个尺寸都来自数值字段，调用者无法传入表达式或脚本。尺寸关联的原理见 [FreeCAD 表达式说明](https://github.com/FreeCAD/FreeCAD-documentation/blob/main/wiki/Expressions.md)。

两个模板的外形尺寸范围为每轴 8 至 1,000 mm，壁厚或板厚范围为 0.3 至 200 mm。盒体内腔各轴至少 2 mm。提交建模前会检查开口、板柱和孔的位置，避免相交或越界。直接在桌面软件里编辑文件时，工作台的输入检查不会随文档运行。

| 结果字段 | 使用方法 |
| --- | --- |
| `fcstd`、`step`、`stl`、`report` | 每次运行返回的文件路径。原生文档用于继续设计，STEP 保留几何实体，STL 是坐标按毫米解释的三角网格 |
| `size_mm`、`bounds_mm` | 按 XYZ 排列的外形尺寸，以及包围盒最小点和最大点 |
| `area_mm2`、`volume_mm3`、`center_mm` | 实体表面积、体积和按均匀密度计算的形心。建模时独立计算的体积见 `analytic_volume_mm3` |
| `checks` | 记录实际执行的文件回读检查。建模时还会在重新打开的内存副本上将外宽增加 1 mm，确认几何随变量重新计算，随后关闭副本并保留原始文件 |
| `mesh_volume_relative_error` | STL 回读体积与实体体积之差的绝对值除以实体体积。超过 0.3% 时尝试细化，无法达标会报错。这个数值只衡量总体积 |

STEP 和 FCStd 回读时会对比体积、表面积和包围盒，STL 回读时检查闭合情况、三角面数和体积。几何导入导出及网格化依据 [FreeCAD Part 脚本接口](https://github.com/FreeCAD/FreeCAD-documentation-docusaurus/blob/Stable/docs/python-scripting/part-scripting.md)和 [MeshPart 接口](https://github.com/FreeCAD/FreeCAD-documentation/blob/main/wiki/Mesh_FromPartShape.md)。

## 检查与转换已有 STEP

`freecad.step_inspect` 只输出测量结果和 JSON 报告。`freecad.step_convert` 还会写出 FCStd 和 STL。转换后的 FCStd 保存一个静态实体，`parametric` 为假。原始设计的变量和建模历史需要保留设计操作生成的原生文档。

两项操作接收工作区内的 `src` 路径。输入仅限自包含、毫米制、ASCII 文本、单一闭合实体的 AP214 `AUTOMOTIVE_DESIGN` 子集，扩展名为 `.step` 或 `.stp`。可用上表的两份 STEP 样例测试。文件上限为 4 MiB、25,000 条记录、2,048 个面。输入解析器会移除名称和自由文本，校验记录类型、编号、数值、单位与引用关系，再将重建的几何记录交给 FreeCAD。含图纸外链、装配体、复杂自由曲面、注释、转义文本、其他单位或不支持的类型时会拒绝读取。不接收外部 FCStd 项目、宏或脚本。

## 运行环境

工作台根据已配置的 `freecad` 工具定位本机 FreeCAD。Windows 发行包同时包含 `python.exe` 和 `FreeCAD.pyd` 时，优先使用该发行包自带的 Python，以 `-I -B` 隔离运行并禁用字节码写入。其他兼容安装使用 FreeCADCmd。每次运行创建临时配置、数据和缓存目录，校验实际配置位置，限时 90 秒，全程无界面。相关配置项见 [FreeCAD 启动与配置说明](https://github.com/FreeCAD/FreeCAD-documentation/blob/main/wiki/Start_up_and_Configuration.md)。

随附样例使用 FreeCAD 26.3.0 和 Open CASCADE 8.0.2 生成。版本信息和实际执行方式分别记录在 `freecad_version`、`occ_version` 和 `runner` 中。模板要求当前版本支持 `App::VarSet`。
