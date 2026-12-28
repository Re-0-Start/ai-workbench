# 标志、矢量图与应用图标

用 `design.trace` 把位图转为含独立路径的 SVG。交付给设计师时，可以继续用 `design.recolor` 换色，用 `design.icon_set` 生成桌面和网站图标。如果印刷需要每种油墨各一张版，直接把原位图交给 `design.separate`。

## 跑通一套标志交付流程

在含 `wb.cmd` 的目录下运行。各步骤仅访问本地文件，所有结果写入本次运行的新目录。

```powershell
.\wb.cmd describe design.trace
.\wb.cmd flow examples/design/identity.json
```

[六步工作流](../examples/design/identity.json) 从一张[原创几何图标表](../examples/design/marks.png)拆出三个图标，取第一个描摹并换色，生成应用图标，再从原切片单独生成三张印版，最后检查四色在三种底色上的对比度。输入图标表的[可编辑 SVG](../examples/design/marks.svg)也保留在示例目录。

![几何图标表](../examples/design/marks.png)

| 可直接查看的样例 | 适合检查的内容 |
| --- | --- |
| [描摹 SVG](../examples/design/breakwater.svg) · [预览](../examples/design/breakwater-preview.png) | 放大后检查曲线、轮廓与封闭区 |
| [换色 SVG](../examples/design/afterglow.svg) · [预览](../examples/design/afterglow-preview.png) | 保留路径位置，替换四种颜色 |
| [专色图层 SVG](../examples/design/separations.svg) · [预览](../examples/design/separations-preview.png) | 在 Inkscape 逐层隐藏油墨，纸色区域透明 |
| [对比度矩阵 SVG](../examples/design/contrast.svg) · [预览](../examples/design/contrast-preview.png) | 比对不同底色上的字样、比值与通过标记 |

## 调用参数和输出

### 位图转 SVG

`design.trace` 的 `vector` 可直接传给 `design.recolor`、`design.icon_set`、`inkscape.objects` 或 `inkscape.export`。结果也给出 `colors`、路径数和原图、工作图的像素尺寸。每个路径都有稳定的顺序编号。本模块调用 [VTracer 1.0.0 官方 Python 接口](https://pypi.org/project/vtracer/1.0.0/)，将本地解码后的 RGBA 像素传给原生库。

| 输入类型 | 适用参数 |
| --- | --- |
| 彩色标志 | 默认 `kind="color"`、`mode="spline"`。设 `palette` 限定 2 至 32 个色值，省略时按 `max_colors` 自动归并，默认目标 16 色 |
| 平面拼贴或折线图形 | `mode="polygon"` 配合 `layers="cutout"`。默认 `stacked` 会把形状叠放，适合减少细缝 |
| 像素画 | `mode="pixel"`、`speckle=0`，尽量将 `max_edge` 设到覆盖原始尺寸 |
| 黑白线稿 | `kind="stencil"` 将透明区视为白纸，按灰度阈值提取深色部分，用 `ink` 设置一个墨色。底色不均时可试 `adaptive=true` |

例如，将以下内容存入 `stencil.json` 后调用 `.\wb.cmd run design.trace --params stencil.json`。

```json
{
  "src": "examples/design/marks.png",
  "kind": "stencil",
  "ink": "#10363A",
  "threshold": 110,
  "speckle": 2,
  "max_edge": 1280
}
```

默认工作图最长边 1024 像素，上限 1280。SVG 的画布沿用原始宽高，`viewBox` 采用工作图坐标。位图小于上限时不会放大。透明度低于 `alpha` 的像素被忽略，其余按不透明处理，默认阈值为 128。半透明阴影与连续渐变会产生近似色块。为减少小块，可先试增大 `speckle` 或将 `simplify` 调至 0.5 至 1.5 像素。单张图原生描摹限时 45 秒，输出限制为 18,000 条路径及 5 MiB 的最终 SVG。

### 按油墨分版

`design.separate` 接受 `src` 和 `palette`，最多八种油墨。可另给 `paper` 设定纸色。每个可见像素按 sRGB 三通道平方距离分配到最近的油墨或纸色，等距时优先前面的颜色。每种油墨独立描摹二值掩膜，避免遮挡处误出底墨。默认 `pixel` 保留工作图的像素边界。曲线和折线模式会分别拟合各版边界，可能出现缝隙或重叠。

- `vector` 是带 Inkscape 图层的彩色合成 SVG。每个 `plates` 条目包含同画布的黑色透明底 SVG、工作图像素数、对应色值和图层 ID。未用到的颜色见 `unused`。
- `proof` 是分色后、路径拟合前的工作图，`manifest` 是同目录文件的相对路径清单。此流程适合检查色块和套准。正式印刷仍需根据设备校核物理尺寸、色样、陷印和出血。这里不执行 CMYK 或 ICC 转换。

### SVG 换色

`design.recolor` 复用工作台 [Inkscape 模块](desktop.md) 的静态 SVG 过滤器。支持 `fill`、`stroke`、`stop-color`、`color` 属性及受支持的内联样式，匹配 `#RGB` 和 `#RRGGBB` 字面量。输入替换表使用六位十六进制色。每个位置只替换一次，允许交换两种颜色。没有任何变化时返回错误，部分未匹配的色值在 `unmatched` 中。命名色、函数式色值与继承后的计算样式不参与匹配。过滤器会去掉编辑器元数据和自定义属性，图层 ID 与几何形状保留。

### 切图和图标交付

`design.split_sheet` 先按全透明横向间隙分行，再在每行内按纵向间隙分列。默认 `gap=8`，可增大它以保留文字和标志之间的间距。如果底色均匀，用 `paper` 和 `tolerance` 将匹配色转为透明，图形内部同色区域也会被去掉。已知网格时同时给 `rows` 和 `columns`，每次最多 64 格，空格自动跳过。`assets` 按行列顺序返回 PNG、尺寸和原图上的左上、右下坐标，右下边界不包含在切片中。`first` 可作为下一步的输入。

`design.icon_set` 接受位图或静态 `.svg`。SVG 经 `inkscape.export` 检查并栅格化，另需 Inkscape 和 defusedxml。默认去除透明外边距，按比例居中，四周每侧留出约 6%。用 `background` 设实色底，省略则保留透明。参照 [Pillow 的 ICO 和 ICNS 接口](https://pillow.readthedocs.io/en/stable/handbook/image-file-formats.html#icns)，分别从主图生成各个尺寸。

- `ico` 含 16、24、32、48、64、128、256 像素图层。`icns` 含常规与高分辨率图层，最大 1024 像素。
- `sizes` 选择独立 PNG 尺寸。结果含 `png` 列表、`largest` 最大独立 PNG 和 `manifest` 网站图标清单。清单仅提供 `icons` 字段，适合并入已有网站清单。
- `upscaled=true` 表示至少一个尺寸放大了工作位图。细部质量取决于原图，建议提供矢量源稿或较大的透明 PNG。

### 对比度矩阵

`design.contrast` 检查最多 16 个前景色和 8 个背景色。返回 SVG、CSV、逐对数值和指定目标下通过的组合数。`aa`、`aaa` 对应普通文字，`large_aa`、`large_aaa` 对应大号文字，`non_text` 给出有意义的界面线索或图形所用的 3 比 1 阈值判断。

按 W3C 的 [WCAG 2.2 相对亮度和最低对比度](https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html)、[增强对比度](https://www.w3.org/WAI/WCAG22/Understanding/contrast-enhanced.html) 和 [非文本对比度](https://www.w3.org/WAI/WCAG22/Understanding/non-text-contrast.html) 计算。直接用未舍入数值判断通过与否，SVG 显示截取到三位小数的比值。未达到目标时，保持背景不变，尝试在 sRGB 中逐步将前景调向黑色或白色，并对量化后的候选色重新计算。`suggestion` 为空表示已通过或固定背景下没有达到目标的前景色。结果只覆盖给定的实色组合。文字大小、图形含义、标志例外、相邻色及完整页面仍需单独检查。

## 运行环境和来源

位图输入限制为单帧 PNG、JPEG、WebP 或 BMP，单文件不超过 48 MiB，最多 2000 万像素且单边不超过 16384 像素。按 EXIF 方向读取并以 sRGB 数值处理。位图描摹和专色分版使用 Windows x64 的 CPython 稳定 ABI 扩展。本机工作台使用 CPython 3.13。专色分版另需 NumPy。所有网络链接只供追溯，工具运行时不下载组件。

[visioncortex/vtracer](https://github.com/visioncortex/vtracer) 在工作台[平面设计与矢量绘图快照](rankings.md#graphics)中列第 4 位，快照记录为 7,777 星。已将 [PyPI 1.0.0](https://pypi.org/project/vtracer/1.0.0/) 的 `cp38-abi3-win_amd64` wheel 与 [PyPI JSON](https://pypi.org/pypi/vtracer/1.0.0/json) 提供的 SHA-256 核对，随后仅提取原生扩展和随包的 CycloneDX 清单。独立工作进程在每次载入前检查该扩展的大小与 SHA-256。

[来源、摘要与依赖声明](../resources/design/SOURCES.json) · [VTracer 许可](../resources/design/LICENSE.vtracer.txt) · [上游软件物料清单](../resources/design/vtracer-py.cyclonedx.json)。上游 wheel 给出的许可选项为 MIT 或 Apache-2.0，本包附带 MIT 文本。依赖许可与来源另见同目录 `notice-*.txt`。
