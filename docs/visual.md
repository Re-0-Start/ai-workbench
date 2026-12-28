# 静态图片处理与对照

`visual` 提供 12 个离线操作。把工作目录指向包含 `examples/visual` 的目录，即可用随包的测试图检查两条流程。两张输入图都用几何图形、色阶与透明度渐变合成，不需要下载素材。

```powershell
python wb.py find 图片缩放
python wb.py describe visual.composite
python wb.py flow examples/visual/resize-comparison.json
python wb.py flow examples/visual/creative-composite.json
```

## 先看两个例子

[缩放对照流程](../examples/visual/resize-comparison.json) 把同一张 [1024 × 640 测试图](../examples/visual/test-pattern.png) 分别交给 Pillow 与 ImageMagick 7。两个步骤共用裁切、方向和尺寸规则。等比放入 399 × 249 的范围后，实际图像为 398 × 249。最后一步读取 `$pillow.image` 和 `$magick.image`。

![Pillow 与 ImageMagick 的缩放结果、差异和细节](../examples/visual/resize-comparison-review.png)

这次样例中只有 3 个像素出现可见数值差异，单通道最大差为 1 级。差异图用了 255 倍增益，以便看见细微差别。不同引擎版本或硬件可能改变舍入结果。请在原尺寸下查看放射状细线、文字和透明渐变的边缘，再判断是否符合用途。数值只能说明两份结果相差多少。

[抠图合成流程](../examples/visual/creative-composite.json) 从 [绿底色环](../examples/visual/test-key.png) 生成带透明通道的图层，缩放后叠到测试图右上角。随后提取六个主色，独立生成一份 12 色版本，再检查渐变色带、边缘和透明度的变化。此流程只需 Pillow 和 NumPy。

![合成图和十二色版本的对照](../examples/visual/creative-composite-review.png)

![合成图的主色及有效像素占比](../examples/visual/sample-swatches.png)

## 选用操作

| 操作 | 用法 | 主要结果 |
| --- | --- | --- |
| `visual.resize` | 传入 `src`、`width`、`height`。可指定 `crop` 和 `mode` | `image`、实际尺寸、原图取样框和成品内容框 |
| `visual.resize_magick` | 同上，通过已配置的 `magick` 调用 ImageMagick 7 | 同上，独立成图 |
| `visual.extend` | 至少给一边正值，支持 `left`、`top`、`right`、`bottom`。填充可选 `solid`、`mirror`、`edge` | `image` 与原画面的 `content_box`，原区域逐像素保留 |
| `visual.palette` | 设置 `count` 为 1 至 32，透明像素不计入主色 | `colors` 按权重排序，每项包含 `hex`、`weight`。另有 `swatches` 色卡 |
| `visual.quantize` | `count` 为 2 至 32，或指定 `palette` 十六进制颜色数组 | `image`、`palette`、`indexed`。不透明图写索引 PNG，含透明度时写 RGBA |
| `visual.tone` | `exposure` 为 −4 至 +4 EV，`contrast`、`saturation` 默认为 1，`shadows`、`highlights` 为 −1 至 1 | 可带 `mask` 的调光图，保留原透明度 |
| `visual.color_transfer` | 另给 `reference`。控制 `strength` 总强度和 `lightness` 亮度匹配比例，可带 `mask` | `image` 及两图的 Oklab 均值 |
| `visual.retouch` | `strokes` 内填写 `from_x`、`from_y`、`to_x`、`to_y`、`radius`。可选 `clone` 或 `heal` | `image` 与笔触数 |
| `visual.key` | 给出背景 `color`、阈值 `tolerance`、过渡宽度 `softness` 和去底色强度 `despill` | 透明图 `image`、灰度图 `matte` 和平均不透明度 `coverage` |
| `visual.composite` | `src` 为底图。按从下到上的顺序提供 `layers`，每层可指定位置、宽度、不透明度、蒙版和混合模式 | `image` 和各层实际可见框 `placements` |
| `visual.contact_sheet` | `sources` 放 1 至 48 张图，设置列数、单元格宽高、间距和编号 | `image` 及每张图的位置、原始尺寸和序号 |
| `visual.compare` | 比较同尺寸的 `src` 和 `reference`，增益 `gain` 为 1 至 255 | 数值 `metrics`、原尺寸灰度差异图 `difference` 和放大对照 `preview` |

### 裁切和画布

坐标原点在校正 EXIF 方向后的左上角。位置和尺寸使用整数像素。返回框按 `[left, top, right, bottom]` 排列，排除右、下边界。可先用 `crop` 的 `x`、`y`、`width`、`height` 精确截取图像。裁切框必须完全在原图内。

- `fit` 保持比例，输出宽高均不超过要求的尺寸。
- `fill` 先按目标比例截取尽可能大的整数像素区域，再输出指定尺寸。
- `pad` 等比放入指定画布并与背景合成。默认背景透明，支持 `#RRGGBB` 和 `#RRGGBBAA`。
- `anchor_x`、`anchor_y` 控制裁切或留边的对齐，0 靠左或靠上，0.5 居中，1 靠右或靠下。要原样保留像素并只在四周增加边距，使用 `visual.extend`。

Pillow 路径在浮点线性光空间对预乘透明度的通道分别做 Lanczos 重采样，再还原为 sRGB。ImageMagick 路径以固定命令传入已解码的 RGBA 字节，在线性 RGB 中重采样，再读回 RGBA。外部进程不接收输入文件名、用户参数片段或原图元数据。参考 [Pillow resize](https://pillow.readthedocs.io/en/stable/reference/Image.html#PIL.Image.Image.resize) 与 [ImageMagick 重采样和资源限制](https://imagemagick.org/command-line-options/#filter)。

### 色彩、蒙版与修补

- 色板把像素的透明度作为权重。至多 4096 种 RGBA 值时保留原色，更多时先按每通道 5 位统计加权均值，再在 Oklab 中确定性聚类。实际限色时对每个像素按完整精度找最近色。色板可能少于目标数量。全透明图没有可学习的颜色。限色不保证文件变小。
- 调色与色彩迁移使用 [Björn Ottosson 的 Oklab 变换](https://bottosson.github.io/posts/oklab/)。迁移借鉴 [Reinhard 等人的颜色统计匹配](https://www2.cs.utah.edu/gdc/publications/index.html)，按通道匹配加权均值和标准差，标准差倍率限制为 0.25 至 4。参考图可以不同尺寸。蒙版限制调整范围，统计量仍来自整张图。超出 sRGB 的值会被截断。
- 蒙版与处理前的图像同尺寸。实际权重等于灰度乘以自身不透明度。白色区域生效，黑色区域受保护。合成图层先应用蒙版，再等比缩放到 `width`。左上角 `x` 和 `y` 可为负值，完全在画布外的图层会报错。
- 合成在 sRGB 中按 [W3C source-over 公式](https://www.w3.org/TR/compositing-1/#porterduffcompositingoperators_srcover) 处理透明度。可选 `normal`、`multiply`、`screen`、`overlay`。
- 抠图计算各像素距背景色的 8 位 sRGB 欧氏距离。小于等于阈值的区域透明，向外在 `softness` 距离内平滑过渡，再乘回原图的不透明度。设为 0 时使用硬边。主体和背景同色时也会被去除，建议先查看 `matte`。把已抠好的 `image` 作为图层时无需再叠加同一个蒙版。
- 局部修补始终从原图取样，笔触按顺序写到结果上。每次最多 64 笔，半径 1 至 256 像素。`heal` 用笔触外圈估计颜色差，再通过 `feather` 羽化边缘。若外圈无可用像素则直接克隆。修补的效果取决于所选取样区的纹理。

## 如何读误差

两张图分别在纯黑和纯白背景上合成，每个像素产生六个 0 至 255 范围的通道值。合成保留小数精度。完全透明处隐藏的 RGB 不产生误差，透明度变化仍可被测到。

- `mae` 为六个通道的平均绝对误差，`rmse` 为均方根误差。`psnr_db` 用 `20 log10(255 / rmse)` 计算。完全一致时返回 JSON `null`，此时 `rmse` 为 0。
- `alpha_rmse` 单独衡量不透明度误差。`changed_pixels` 统计任意一个通道发生可见数值变化的像素个数。`peak_xy` 是按行扫描遇到的第一个最大误差坐标，完全一致时也为 `null`。
- 差异图把各像素六个通道的最大绝对误差乘以 `gain`，再截断到 255。增益只改变显示。对照图上排为全图，下排对峰值区域用整数倍最近邻放大。上排的缩略图仅供定位。

## 文件和运行限制

仅接收工作目录或前序步骤内的静态 PNG、JPEG、WebP。单文件至多 64 MiB，每边至多 16384 像素，单图或画布至多 2400 万像素。合成与联系表的输入累计上限为 7200 万像素，缩放后图层也有同样的独立上限。最多 24 个合成图层。大图仍需分配整幅 RGBA 画布和部分浮点通道，建议使用 64 位 Python。ImageMagick 进程最多使用两个线程，外部超时 50 秒。

读取时校正方向并尝试把嵌入的 ICC 配置转为 sRGB。ICC 至多 1 MiB，损坏或不兼容的配置会报错。无配置的 RGB 数据按 sRGB 处理。输出为 8 位 PNG，去除输入的 EXIF、ICC 与备注。多帧图像和高位深 PNG 会被拒绝。参考 [Pillow 方向校正](https://pillow.readthedocs.io/en/stable/reference/ImageOps.html#PIL.ImageOps.exif_transpose)、[ICC 转换](https://pillow.readthedocs.io/en/stable/reference/ImageCms.html#PIL.ImageCms.profileToProfile)、[PNG 的 IHDR](https://www.w3.org/TR/png-3/#11IHDR) 和 [WebP 容器](https://developers.google.com/speed/webp/docs/riff_container)。解码前检查 WebP 尺寸也覆盖 [VP8](https://datatracker.ietf.org/doc/html/rfc6386#section-9.1) 与 [VP8L](https://developers.google.com/speed/webp/docs/webp_lossless_bitstream_specification)。

在包目录运行 `python -X utf8 -m unittest tests.test_visual -v` 可用临时合成图复验。系统路径中没有 `magick` 时，两项真实引擎测试会明确标记为跳过。
