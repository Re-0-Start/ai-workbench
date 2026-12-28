# 影视光效、粒子与 3D LUT

[播放四秒循环《流光》](../examples/vfx/current.mp4) · [修改粒子参数](../examples/vfx/current.json) · [打开《暮色哨塔》的分层流程](../examples/vfx/dusk.flow.json)

![蓝色和琥珀色光丝交错穿过悬浮尘埃](../examples/vfx/current.png)

《流光》为 960 × 540、24 fps 的无声 MP4。粒子随两股旋转的光流运动，每一帧计算投影、亮度和沿过去轨迹的多次采样。独立的散景、浮尘和雾层也随时间变化。底图、光斑、粒子和示例场景均由程序生成，无需下载素材。

在工作台 **capsule** 目录执行以下命令。第一条重新渲染循环，第二条用自带的山谷底图和透光图完成六步合成。结果分别保存在工作目录下新建的 AIWB-output 子目录中。

```powershell
.\wb.cmd run vfx.loop --params .\examples\vfx\current.json --workspace .\examples\vfx
.\wb.cmd flow .\examples\vfx\dusk.flow.json --workspace .\examples\vfx
```

## 从画稿到镜头

![暮色中的山谷、太阳与林间瞭望塔原稿](../examples/vfx/dusk.png)

![加入窗灯辉光、斜射光束、镜头鬼影、浮尘和暖调查找表的效果](../examples/vfx/graded.png)

[《暮色哨塔》流程](../examples/vfx/dusk.flow.json) 先提取窗灯和天空的高光，再用[灰度透光图](../examples/vfx/shaft.png) 塑造林间光束。第三步把镜头光源对准太阳，第四步加入薄雾和浮尘。最后生成 17 点的暖调 LUT，按 72% 强度套用。可以在每一步检查单独的光效，或替换透光图重新布光。

| 操作 | 输入和可调效果 | 主要输出 |
| --- | --- | --- |
| `vfx.bloom` | `src` 底图。`threshold` 和 `knee` 决定高光区，`radius` 控制散射范围，`halation` 控制暖色边缘，`streak` 控制水平拉丝 | 合成图 `image`、黑底光效 `light`、透明层 `overlay` |
| `vfx.rays` | `src` 底图。`x` 和 `y` 指向光源，`reach` 控制光束延伸，`gobo` 可用灰度图指定透光区域 | `image`、`light`、`overlay` |
| `vfx.flare` | `src` 底图。`color`、`scale`、`blades`、`streak`、`ghosts` 分别调整颜色、大小、光圈叶片数、光条和鬼影 | `image`、`light`、`overlay` |
| `vfx.field` | 单帧粒子、雾气与焦外光斑。可用 `src` 叠到底图上，省略时使用黑底 | `image`、`light`、`overlay` |
| `vfx.loop` | 将 `field` 相同的参数按 `fps` 和 `frame_count` 渲染一个周期，`src` 可选静态底图 | 无声 `video`、首帧 `preview`、可选 `frames_zip` |
| `vfx.lut_create` | 选择 `look` 风格和 `size`，再调 `contrast`、`saturation`、`temperature`、`mix` | `lut` 为 .cube 文件，`preview` 图中每对色条上方是原色，下方是映射结果 |
| `vfx.lut_apply` | `src` 底图与 `lut` 文件，`mix` 控制套用强度，保留底图透明度 | `image` 与 LUT 单边采样数 `size` |
| `vfx.shot` | `src` 为短视频。可组合上述四种光效和三维查找表 | `video`、`preview`、`frame_count`、`fps`、`duration`、`has_audio` 及可选 `frames_zip` |

## 把光效用于自己的素材

**给短视频加光。** 以下参数可直接交给 `vfx.shot`。保留第 1 至 4 秒的画面和声音，提亮窗灯并加入少量漂浮颗粒。要加 LUT，可再传入 `"look": {"lut": "look.cube", "mix": 0.6}`。

```json
{
  "src": "shot.mp4",
  "start": 1,
  "end": 4,
  "fps": 24,
  "bloom": {"threshold": 0.8, "halation": 0.47, "radius": 0.04},
  "field": {"seed": 34, "trails": 0, "mist": 0.17, "bokeh": 0.13, "dust": 0.2}
}
```

- 至少指定一项，固定顺序为 `bloom` → `rays` → `flare` → `field` → `look`。各光效使用对应静帧操作的参数。使用 `{}` 开启某一组默认光效。`look` 需提供 `lut`。所有光效共用顶层的 `mask`。
- 时间单位为秒，包含 `start`，排除 `end`。省略出点时读取到片尾。画幅按显示方向和像素比例校正，帧率转换为指定整数值，默认 24。变帧率或音视频时长不同的素材应先检查切点。保留首条音轨时转为 48 kHz 立体声 AAC，设 `mute=true` 可静音。字幕、章节和其他音轨不会随成片导出。
- `x` 和 `y` 取 0 至 1 时覆盖整个画面，原点在左上角，允许光源位于画面外。光源和蒙版在镜头中固定。`mask` 必须与成片同尺寸，灰度乘以自身透明度决定每个效果的混合量，黑色保护原图。`gobo` 决定光束从哪里发出，省略时从底图亮部取样。光束仅基于屏幕内的取样，不推测画面外的遮挡关系。

**给动画导出透明粒子序列。** 把下列参数交给 `vfx.loop`，可获得一套 48 张 PNG，文件名从 `frame_0000.png` 开始。按 24 fps 导入合成软件后播放两秒。将 `trails` 调为 0 可仅保留雾气、散景与浮尘。

```json
{
  "width": 640,
  "height": 360,
  "fps": 24,
  "frame_count": 48,
  "transparent": true,
  "seed": 67,
  "hot": "#FFA354",
  "cool": "#479FF5",
  "slope": -0.47,
  "phase": 0.67
}
```

- `center` 和 `slope` 控制光流中心与相对高差，`trails`、`dust`、`bokeh`、`mist` 分别控制光轨、悬浮颗粒、散景和雾。改变 `seed` 可重排粒子。各层有独立的随机序列，关闭某一层不改变其他层的布局。
- `phase` 是循环的起始位置。第 `i` 帧使用 `phase + i / frame_count` 的小数部分，不重复首帧。保持其余参数一致，用 `vfx.field` 传入该相位即可预览单帧。MP4 文件包含一轮动画，连续播放取决于播放器设置。`vfx.shot` 的粒子在所选区间内走完一轮，底片本身仍按原有时间变化。
- 透明序列要求省略 `src`。`transparent=true` 会自动生成 RGBA 压缩包，MP4 和首帧预览仍然为黑底。普通 `png_zip=true` 输出合成后的 RGB 逐帧包。未请求序列时 `frames_zip` 为空字符串。
- `overlay` 和透明序列采用直通透明度，供常规 sRGB 图层叠加使用，叠在黑色上可还原黑底光效。在有颜色的底图上，普通叠加会遮住部分底色。需要与本模块的合成一致时，可将 `light` 在**线性光**中以滤色模式叠加。内部先将光效能量 `E` 压缩为 `1 − exp(−E)`，再与预乘的底图颜色滤色。透明底图的辉光会扩展到原轮廓之外。MP4 使用黑色衬底处理底图的透明区域。

## 调色与格式

- `copper` 给暗部加青色、亮部加暖色，`moonlight` 偏冷，`silver` 为黑白风格。选择 `identity` 并保留其他默认值可生成恒等表。生成时的 `mix` 会写入表格，套用时可再次混合。
- .cube 文件采用 UTF-8，至多 16 MiB，每行最多 1024 字符。接受单张 `LUT_3D_SIZE` 表、可选的双引号 `TITLE`、`DOMAIN_MIN` 和 `DOMAIN_MAX`。单边 2 至 65 个点，数值须为 −16 至 16 之间的有限数。三轴输入范围均须递增，最小跨度为 0.000001。默认输入范围为 0 至 1，越界输入夹到表格边缘。含 1D 预处理表或其他指令的文件会报错。
- LUT 应用于编码后的 sRGB 值。素材按 8 位 SDR 处理，Log、HDR 或其他工作色域需要先转换。静帧输入为单张 PNG、JPEG 或 WebP，最多 64 MiB、840 万像素，长边不超过 8192。底图沿用原尺寸，无底图时默认 960 × 540。
- 视频读取沿用[本地视频模块](video.md)的格式和边界检查。成片为 H.264 MP4，8 位 4:2:0。宽高必须为 16 到 4096 的偶数，每帧最多 210 万像素。每段 2 至 360 帧、1 至 60 fps，总像素上限 2.1 亿，导出帧包时上限为 9600 万。`vfx.shot` 单次最多 12 秒。RGB 临时缓冲占每像素 3 字节，完成或报错后释放。长镜头可以分段处理。

## 验证与依据

在包目录运行 `python -B -X utf8 -m unittest tests.test_vfx -v`。测试使用临时合成画面与音轨，检查蒙版、透明边缘、光束方向、粒子周期、四面体插值、H.264 回读和音频保留，并将生成的表交给 FFmpeg 独立交叉验证。没有随包 FFmpeg 时，相应测试会标为跳过。

对随附样片解码后，以 320 × 180 RGB 计算相邻帧各通道的平均绝对差。96 帧均不同，首尾接缝为 9.73，其他相邻帧为 8.92 至 9.99，按 0 至 255 计。接缝变化在常规运动范围内。

光效颜色转换依据 [W3C 的 sRGB 转换公式](https://www.w3.org/TR/css-color-4/#color-conversion-code)。屏幕空间光束参考 Kenny Mitchell 的 [GPU Gems 3 第 13 章](https://developer.nvidia.com/gpugems/gpugems3/part-ii-light-and-shadows/chapter-13-volumetric-light-scattering-post-process)。LUT 按 [Adobe Cube 格式第 7 节](https://kono.phpage.fr/images/a/a1/Adobe-cube-lut-specification-1.0.pdf#page=9) 使用红通道优先变化的采样顺序。插值方法可对照 [OpenColorIO 插值枚举](https://opencolorio.readthedocs.io/en/latest/api/enums.html#interpolation) 和 [FFmpeg lut3d](https://ffmpeg.org/ffmpeg-filters.html#lut3d)。逐帧编码依照 [FFmpeg rawvideo 格式](https://ffmpeg.org/ffmpeg-formats.html#rawvideo) 提供像素格式、画幅和帧率。
