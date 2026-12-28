# 二维动画制作

[播放原创片头《潮汐来信》](../examples/animation/letters.mp4) · [查看可编辑的场景参数](../examples/animation/letters.json)

![海上帆船、灯塔、飞鸟与夕阳](../examples/animation/letters.png)

这段 4 秒的无声片头由 359 个图层和变换组构成，画幅 960 × 540，每秒 24 帧。船体、桅杆和帆跟随 `cutter` 组起伏，旗子保留独立动作。`beacon` 控制灯塔光束，三个 `gull` 组各带两片独立转动的翅膀。场景全部由几何图形、曲线、关键帧和本机文字组成，修改 JSON 即可重拍。

在工作台的 `capsule` 目录打开 PowerShell，以下命令分别渲染片头和运行原画制作流程。两者都在工作目录的 `AIWB-output` 下新建结果目录。

```powershell
.\wb.cmd run animation.motion --params .\examples\animation\letters.json --workspace .\examples\animation
.\wb.cmd flow .\examples\animation\paper.flow.json --workspace .\examples\animation
```

## 从原画到样片

[《信纸船》制作流程](../examples/animation/paper.flow.json) 使用随附的三张白底线稿，完整执行七种操作。把 `examples/animation` 设为输入目录即可复现。以下两张图分别展示套准检查和上色后的镜头表。

![红色标记前一张原画，蓝色标记后一张原画](../examples/animation/paper-onion.png)

![信纸船的原稿、平涂和最终合成](../examples/animation/paper-board.png)

[查看合成后的动态 WebP](../examples/animation/paper.webp)。摄影表里每轮曝光依次为 4、2、4、2 帧，循环两次，共 24 帧。用 12 fps 播放正好 2 秒。流程另生成一条 3.5 秒的分镜预演，便于逐镜检查制作阶段。

| 操作 | 使用场景与主要输入 | 关键结果 |
| --- | --- | --- |
| `animation.onion_skin` | 用 `current` 对照 `before` 和 `after`。每组按由近到远排列，尺寸必须一致。白纸深线用 `ink`，透明彩稿用 `alpha` | `image` 为套准图，`ghosts` 只含彩色参考层。`opacity` 控制最近一张的强度，`falloff` 控制每多隔一张的衰减 |
| `animation.ink` | 清理深色墨线，给每个闭合色块指定一个 `{x,y,color}` 色点 | `lines` 为透明墨线，`flats` 为平涂，`image` 为合成图，`regions` 列出每块填色面积 |
| `animation.motion` | 创建矢量场景、片头标题、动线和图片层。示例取静态海景的 `preview` 作为底片 | 无损动态 WebP、PNG 预览和关键帧摄影表 |
| `animation.exposure` | 把多张原画编到 `layers[].cels` 中。停留时间用 `hold` 指定 | 分层合成和逐帧摄影表，便于检查一拍二、停格与空白帧 |
| `animation.breakdown` | 把动态 WebP、GIF 或 APNG 还原成指定帧率的曝光清单 | `cels` 可传给 `animation.exposure` 的某一层。`report` 记录每次换画和循环接缝处的变化量 |
| `animation.animatic` | 用 `shots` 指定镜头图片、`hold` 帧数和可选 `note`。完整保留画面比例，按顺序硬切 | 动态分镜、`board` 分镜总览、`cutlist` 镜头表及摄影表。备注只写在总览和镜头表中 |
| `animation.to_video` | 将一轮动画按 `fps` 转成恒定帧率的 H.264 MP4 | 无声 `video`。透明区域使用 `matte` 底色，奇数宽高在右侧或下侧补一像素 |

### 接到 Tahoma2D

在《信纸船》流程的 `steps` 数组末尾追加下面的步骤，可以把 `timing` 还原的八段曝光展开成 24 张 `Level.0001.png` 起编的原画及配套曝光表。这里输出的是供 Tahoma2D 导入的图片序列。交给桌面软件前先核对帧率与画幅。

```json
{"id": "level", "op": "tahoma.level", "params": {"drawings": "$timing.cels", "fps": "$timing.fps"}}
```

### 清线和曝光的约定

- `black` 及以下的亮度变为实线，`paper` 及以上变为透明，中间按比例保留。纸面有孤立噪点时可打开 `noise_filter`。细线较多时先检查中值滤波是否损伤细节。
- `edge_alpha` 决定阻隔填色的墨线强度。默认值 128。程序按上下左右连通关系填色，检测到色块延伸到画布边缘时会报错。先检查线条是否有缺口。需要涂到边界时再设 `allow_open=true`。每个连通区域只放一个色点，避开墨线。平涂会在墨线下多铺一像素，`regions` 的面积只计原始连通区域。
- 曝光层自下而上排列。`start` 是起始帧，图层和原画上的 `x`、`y` 偏移量相加，透明度相乘，原画保持原始像素尺寸。默认画幅取第一张原画。`hold` 缺省为 1，省略 `src` 表示空白帧。轨尾 `tail` 可选 `clear` 清空、`hold` 保留最后一格、`loop` 循环，默认清空。未填 `frame_count` 时按最长轨道结束位置计时。

## 创建透明动效

以下参数绘制一条渐显的三次贝塞尔曲线，叠加一个逐渐浮现的中文标题。交给 `animation.motion` 即可得到 48 帧的透明动画和含全部逐帧 PNG 的 ZIP。

```json
{
  "width": 480,
  "height": 240,
  "frame_count": 48,
  "fps": 24,
  "png_zip": true,
  "layers": [
    {
      "kind": "bezier",
      "points": [[68, 155], [200, 126], [302, 184], [412, 140]],
      "fill": "#ff864c",
      "stroke_width": 5,
      "reveal": 0,
      "keyframes": [{"frame": 23, "reveal": 1, "ease": "ease_in_out"}]
    },
    {
      "kind": "text",
      "text": "归 航",
      "font": "serif",
      "font_size": 62,
      "x": 240,
      "y": 118,
      "opacity": 0,
      "fill": "#163852",
      "keyframes": [{"frame": 18, "y": 88, "opacity": 1, "ease": "ease_out"}]
    }
  ]
}
```

### 场景规则

画布左上角是 `(0,0)`，向右为正 X，向下为正 Y。`background` 可用 `#RRGGBB` 或 `#RRGGBBAA`，再填 `background_end` 可生成从上到下的渐变。默认底色透明。`supersample` 默认为 2，试拍可改为 1。

| `kind` | 几何和外观 |
| --- | --- |
| `group` | 定义变换组。给它一个唯一 `id`，在后续子层中用 `parent` 引用。按顺序继承坐标、旋转、缩放、可见区间和透明度。父层透明度逐个乘到子层上 |
| `rect`、`ellipse` | 以局部原点为中心，指定 `width`、`height`。矩形可用 `radius` 添加圆角 |
| `polygon` | 至少 3 个局部坐标点，自动闭合并用 `fill` 填色 |
| `line`、`bezier` | 折线至少 2 个点。三次曲线从一个起点开始，每段再给两个控制点和一个终点。`stroke_width` 控制线宽，`fill` 控制线色，`reveal` 从 0 到 1 按近似弧长显现 |
| `text` | 单行 `text` 和像素字号 `font_size`。`font` 可用 `sans`、`bold`、`serif`、`mono`。中文优先选系统雅黑或宋体。实际字形随本机字体而变 |
| `image` | 用 `src` 指定本地静态图片，默认按原尺寸居中于局部原点。只设宽或高可等比缩放，两者都设时使用给定尺寸 |

- 图层按列表顺序绘制，后面的覆盖前面的。`start` 包含起始帧，`end` 不包含结束帧。旋转以顺时针度数表示。`scale` 和 `scale_x`、`scale_y` 相乘，负轴缩放可镜像。图层初始位置为 `(0,0)`，默认旋转为 0，默认倍率与透明度为 1。
- `keyframes` 按帧号严格递增。每个属性独立插值，可修改位置、旋转、缩放、透明度、颜色或描线进度。未在第 0 帧指定的属性使用图层初始值。`ease` 作用于到达该关键帧的区间，支持 `linear`、`hold`、`ease_in`、`ease_out`、`ease_in_out`、`back_out` 和 `spline`。
- `spline` 用相邻关键帧及时间间隔估算切线，能保留穿过中间关键帧的速度。首尾值相同时按周期估算端点切线。样条和回弹可能越过关键帧值。做 96 帧循环时可把第 96 帧设为与第 0 帧相同的状态，实际只渲染第 0 至 95 帧。

## 输出与限制

`animation.motion`、`animation.exposure`、`animation.animatic` 都返回 `animation`、`preview`、`xsheet`、`frame_count`、`fps`、`duration_ms`、`width` 和 `height`。`preview` 取中间帧。`png_zip=true` 时额外返回 `frames_zip`，从 `frame_0000.png` 编号，保留停格与透明度。摄影表为 UTF-8 CSV，包含每帧的起始时间和实际持续毫秒数。时间按累计帧号舍入，24 fps 的整秒片段不会因逐帧取整而缩短。`loop=0` 表示 WebP 无限循环。

动图导入读取一次循环，跳过 APNG 的独立封面。未指定时长或时长为零的帧按 100 毫秒处理。实际曝光按累计时间换算。`source_ms` 记录原片时长，`dropped` 记录量化后没有占到任何输出帧的源帧数。`breakdown` 合并连续且逐像素相同的帧。`change` 和 `seam_change` 是预乘透明度后四个通道的平均绝对差，范围 0 到 1。首尾接缝的变化量可与正常换画处比较，是否需要调整还要看动作本身。

- 读取工作区内的静态 PNG、JPEG、WebP，单张最多 48 MiB、1600 万像素。种子点填色最多 840 万像素。动态 WebP、GIF 或 APNG 最多 256 MiB、1200 个源帧。
- 输出为 1 到 60 的整数帧率，每个片段 2 到 600 帧。画布每边最多 4096 像素，单帧最多 840 万像素，采样后的单帧最多 1800 万像素。整段最多 5.2 亿输出像素。导出 PNG 包时整段最多 1.5 亿像素。大场景另有图层、顶点、过度重绘与文件大小限制。长片可按镜头分段制作。
- 除 MP4 导出外都使用本机 Pillow，平涂还使用 NumPy。MP4 导出需要支持 `libx264` 的本机 FFmpeg。临时 RGB 缓冲文件每像素 3 字节，完成或报错后自动关闭。视频渲染使用 `yuv420p`，要保留透明通道请使用 WebP 或 PNG 序列。

编码按 [WebP 容器规范](https://developers.google.com/speed/webp/docs/riff_container#animation) 写入带时间的帧矩形，用替换模式清除旧像素。[Pillow WebP 文档](https://pillow.readthedocs.io/en/stable/handbook/image-file-formats.html#webp) 说明了无损图像编码与逐帧时长的读取方式。样片按 [FFmpeg rawvideo 输入格式](https://ffmpeg.org/ffmpeg-formats.html#rawvideo) 提供明确的画幅、像素格式和帧率。
