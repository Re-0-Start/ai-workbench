# 用同一份灯塔素材试做海报、分层画稿和动画曝光

[查看 Natron 合成图](../examples/desktop/out/lighthouse.png) · [下载可编辑 KRA](../examples/desktop/out/lighthouse.kra) · [打开通用 ORA](../examples/desktop/out/lighthouse.ora) · [查看色键蒙版](../examples/desktop/out/matte.png) · [查看样例流程](../examples/desktop/lighthouse.flow.json)

在工作台根目录执行下方命令即可复现样例。所有输出都写入新的运行目录。

~~~powershell
.\wb.cmd flow examples/desktop/lighthouse.flow.json --workspace .
~~~

流程使用两份原创矢量素材。[海面与标题](../examples/desktop/horizon.svg)由 Inkscape 渲染，同时输出[转曲标题](../examples/desktop/out/title.svg)和[背景 PDF](../examples/desktop/out/horizon.pdf)。[灯塔与海岬](../examples/desktop/beacon.svg)先铺在纯绿底上，便于检查 Natron 色键。Natron 去除绿幕，再将前景叠放在暮色海面上。Krita 画稿中保留了两个可见图层和一个隐藏的原始绿幕参考层。

最后两张画面各停留 6 帧，以每秒 12 帧展示。工作台生成 12 张四位编号的 PNG、[曝光表](../examples/desktop/out/exposure.csv)和[两条 Audacity 时间标签](../examples/desktop/out/labels.txt)。样例目录只保留代表性成品，运行流程即可获得全套帧。[本机运行记录](../examples/desktop/out/measurements.json)列出每步耗时和所附文件的 SHA-256。不同机器的字体、软件版本和缓存会影响耗时及渲染。重新导出时，PDF 和分层文档中的时间信息可能改变文件摘要。

## 选择操作

| 操作 | 用途 | 本机需要 |
| --- | --- | --- |
| `inkscape.objects` | 读取图形、组和文字对象的坐标、宽高及 ID | Inkscape、defusedxml |
| `inkscape.export` | 输出 PNG、PDF 或纯 SVG，可选内容边界、单对象或文字转曲 | Inkscape、defusedxml、Pillow |
| `krita.stack` | 将静态图按底层到顶层顺序组装为 ORA，同时生成合成图与缩略图 | Pillow |
| `krita.document` | 用 Krita 把同一图层清单导出为原生 KRA，同时保留 ORA | Krita、defusedxml、Pillow |
| `krita.preview` | 读取 KRA 或 ORA 中已保存的合成图、图层清单及缩略图 | defusedxml、Pillow |
| `natron.key` | 用 ChromaKeyer 抠像，输出带透明度的前景和单独的灰度蒙版 | NatronRenderer、OpenFX、Pillow |
| `natron.merge` | 用 Merge 在场景线性空间中合成等大的前景和背景 | NatronRenderer、OpenFX、Pillow |
| `tahoma.level` | 生成可在 Tahoma2D 中加载的全彩动画层与曝光表 | Pillow |
| `audacity.labels` | 将时间点、区间或频段标签写成 UTF-8 文本 | Python 标准库 |
| `audacity.read_labels` | 将标签轨文本转回结构化标签，可直接传给写入操作 | Python 标准库 |

### SVG 对象与印刷导出

`inkscape.objects` 通过 Inkscape 的边界查询返回 CSS 像素坐标。匿名图形在临时副本中获得 `wb_00001` 形式的 ID，用 `generated` 标识。源文件内容不变时，可在 `inkscape.export` 的 `object_id` 中复用这些 ID。若图形树已变动，先重新查询。`object_id` 优先于 `area`。整页用 `page`，收紧到绘图内容用 `drawing`。PNG 支持设置 `width` 后按比例缩放。PDF 或纯 SVG 可设 `outline_text=true`，输出中的文字转为路径，源文件仍可编辑。字体缺失时遵循本机的字体替换结果。

~~~json
{"src":"examples/desktop/horizon.svg","format":"svg","object_id":"title","outline_text":true}
~~~

输入限制为 5 MiB、24,000 个节点和 48 层嵌套。解析后按静态标签及属性白名单重建临时副本，只允许文档内部的引用，检查递归和展开规模。支持路径、形状、文字、渐变、剪裁、蒙版以及有限的内联样式。脚本、事件、外链、位图、滤镜、样式表、动画和复杂扩展不受支持。查询时限 45 秒，单次导出时限 75 秒。参数语义见 [Inkscape 手册](https://manpages.debian.org/unstable/inkscape/inkscape.1.en.html)与 [Inkscape 输出动作](https://inkscape.gitlab.io/inkscape/doxygen/actions-output_8cpp_source.html)。

### 图层顺序与预览

`krita.stack` 和 `krita.document` 接受同一组参数。画布尺寸用 `width`、`height` 指定。`layers` 数组从底层开始，每层可以设置 `name`、`x`、`y`、`opacity` 和 `visible`。坐标以画布左上角为原点，允许负偏移。每层保留原始尺寸，使用正常混合。最多 48 层，总像素量不超过 7200 万。工作台会将单帧 PNG、JPEG 或 WebP 按方向标签校正，转为 8 位 RGBA，按 sRGB 处理，不执行专业印刷色彩校准。

`krita.document` 只把工作台新生成的 ORA 送给 Krita，随后核对画布尺寸、图层数量和合成图。隔离配置下首次建立资源库可能耗时数十秒，导出时限 150 秒。`krita.preview` 直接在压缩包中读取固定的 XML 与 PNG 条目，不展开目录或执行项目内容。图层清单按文档顺序列出，通常是自上而下。`visible` 记录图层自身的开关。优先读取 `mergedimage.png`，缺失时退回到文档自带预览。`source` 标明取图来源，`width` 和 `height` 为画布尺寸，`image_width` 与 `image_height` 为实际取出的图像尺寸。分层文件最大 480 MiB，不支持 ZIP64、加密包或超过 4096 项的压缩包。画布和单张图像均限每边 8192 像素、总面积 2400 万像素，单张图像文件限 100 MiB。

格式和调用方式参见 [OpenRaster 文件结构](https://www.openraster.org/baseline/file-layout-spec.html)、[OpenRaster 图层规范](https://www.openraster.org/baseline/layer-stack-spec.html)、[Krita 命令行导出](https://docs.krita.org/en/reference_manual/linux_command_line.html)及 [KRA 文件说明](https://docs.krita.org/en/general_concepts/file_formats/file_kra.html)。

### Natron 单帧节点

`natron.key` 的 `key_color` 使用十六进制 sRGB 色值，默认 `#00ff00`。`angle` 控制接受范围，压制范围为其三分之一。减小 `gain` 会让更多像素成为背景，增大 `lift` 会收紧过渡。输出蒙版中白色表示保留。`natron.merge` 将 `foreground` 接入 A，`background` 接入 B，`mix=0` 保留底图，`mix=1` 使用完整效果。`over` 适合带透明度的前景。`mask` 保留底图位于前景透明度范围内的部分，`stencil` 保留相反部分。其他混合运算遵循 OpenFX 的预乘像素规则。Natron 的线性光合成与 ORA 预览的普通叠加可能产生不同的半透明边缘。

单帧上限 1000 万像素，时限 90 秒。本机测试使用 Natron 2.5。安装内需保留自带 PySide、OpenFX 和 Natron 的 OCIO 配置。该版本在 Windows 上的 OCIO 加载器对中文路径支持有限，运行时会在系统本地纯 ASCII 临时路径中暂放自带配置及 sRGB 转换曲线。源素材和工作区仍可使用中文路径。程序只运行工作台内的固定节点脚本 [natron_graph.py](../resources/desktop/natron_graph.py)，参数以 JSON 提供，图像经过重新编码。没有用户脚本、项目文件、任意节点或任意命令参数入口。

接口依据为 [Natron 后台渲染](https://natron.readthedocs.io/en/rb-2.5/devel/natronexecution.html)、[Merge 运算](https://natron.readthedocs.io/en/rb-2.5/plugins/net.sf.openfx.MergePlugin.html)、[ChromaKeyer 参数](https://natron.readthedocs.io/en/rb-2.5/plugins/net.sf.openfx.ChromaKeyerPlugin.html)及 [Write 输出尺寸](https://natron.readthedocs.io/en/rb-2.5/plugins/fr.inria.built-in.Write.html)。

### Tahoma2D 和 Audacity 交接

`tahoma.level` 的 `drawings` 按时间排序，`hold` 表示一张图保留的帧数。每一帧均写成独立的 `Level.0001.png` 等文件。展开后最多 960 帧和 1.2 亿像素。按照 [Tahoma2D 动画层加载说明](https://tahoma2d.readthedocs.io/en/latest/working_in_xsheet.html)在文件浏览器中加载 `Level..png`，选择导入当前项目即可保留工作台原件。`fps` 负责计算时长和记录曝光表，场景中应设置相同的帧率。CSV 用于查看曝光安排。

Audacity 的标签文件采用制表符分隔，时间单位为秒，省略 `end` 时得到点标记。需要频段时可设 `low_hz`、`high_hz`，未指定的一端写为 `-1`。每次最多 4096 条，标签正文不接受换行或制表符。在 Audacity 中使用“文件 → 导入 → 标签”。详细格式见 [Audacity 标签手册](https://manual.audacityteam.org/man/importing_and_exporting_labels.html)。

这两种操作均只写入或读取交换文件，不启动对应的图形界面。测试验证了编号、停格、格式和标签往返，未进行两款编辑器的界面导入验收。

## 复核

在安装根目录运行 `python -X utf8 -m unittest tests.test_desktop -v` 可验证纯数据操作及输入边界。要额外调用本机 Inkscape、Krita 和 NatronRenderer，可在当前 PowerShell 会话设置 `$env:AIWB_DESKTOP_SMOKE='1'` 后执行同一条命令。测试素材均在临时目录中构造。
