# 一朵波斯菊的两种画法

想比较画法时，给 `flower.vector` 和 `flower.paint` 传入同一组参数。两个程序各自绘制珊瑚粉花瓣、金黄色花心、橄榄绿茎叶和暖白底色。它们的构图、用色和笔触不同，花瓣数量与输出尺寸一致。

| 操作 | 适合的用途 | 生成文件 | 本地依赖 |
| --- | --- | --- | --- |
| `flower.vector` | 放大排版，单独调整花心或花瓣 | [PNG](../examples/botany/out/cosmos-vector.png) 和 [分层 SVG](../examples/botany/out/cosmos-vector.svg) | Inkscape |
| `flower.paint` | 带纸纹、渗色和水彩边缘的插画 | [PNG](../examples/botany/out/cosmos-paint.png) | Pillow 和 NumPy |
| `pattern.botanical` | 连续印花、墙纸或包装纸 | [PNG](../examples/botany/out/botanical-repeat.png) 和 [SVG](../examples/botany/out/botanical-repeat.svg) | Inkscape |

## 复现样张

两幅单花作品都使用以下默认值。留空也可以。

```json
{"size": 768, "petals": 8, "seed": 42}
```

参数都取整数。`size` 是正方形边长，可选 256 到 1600 像素。`petals` 控制一圈花瓣的数量，可选 5 到 16。`seed` 可取 0 到 100000，控制花瓣弧度、褶皱、着色和枝叶等细节。保持相同的操作、参数和软件环境可复现结果。改变尺寸时，水彩纸纹和色斑会根据采样分辨率重新生成。

矢量版分为纸面、茎叶、花瓣和花心四层。打开 SVG 可在花瓣层选择单片花瓣，调整形状和渐变。水彩版从空白画布开始，按局部花瓣坐标计算色素浓度，叠加纸纹，用颗粒笔触点出花心。两种方法都无需联网、参考图片或字体。

## 连续印花

`pattern.botanical` 使用相同范围的 `size` 和 `seed`，并通过 `palette` 选择配色。可选 `midnight` 深蓝底、`linen` 亚麻白底或 `jade` 绿底。下方为样张参数。

```json
{"size": 768, "seed": 42, "palette": "midnight"}
```

这幅图是一个重复单元，边缘有意裁切花叶。按页面宽高无间距平铺，相邻单元的图形会接合。修改 SVG 时保留页面边界和同一图形的引用关系。导出时选择整页，避免按可见图形边界重新裁切。

## 实现依据与检查

图形和配色由本模块生成。[Inkscape 命令行文档](https://wiki.inkscape.org/wiki/Using_the_Command_Line)说明了整页导出和 PNG 文件参数。[Pillow 绘图接口](https://pillow.readthedocs.io/en/stable/reference/ImageDraw.html)用于生成笔触和遮罩。[NumPy 随机数生成器](https://numpy.org/doc/stable/reference/random/generator.html)用于生成多尺度纸纹和渗色噪声。

在模块根目录运行 `python -X utf8 -m unittest tests.test_botany -v`。若当前进程的 PATH 中有 Inkscape，测试还会实际导出两种 SVG 并检查 PNG 尺寸和内容。工作台运行时由工具配置定位 Inkscape。
