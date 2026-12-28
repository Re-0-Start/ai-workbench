# 本地视频剪辑、合成与交付

这 15 个操作使用工作台指定的 FFmpeg，在独立运行目录生成新文件。每个操作都能从参数对象直接调用，也能作为工作流中的一步。图片返回 `image`，视频返回 `video` 和回读的流信息。后续步骤可引用 `$步骤名.video`。

## 按任务选择

| 目标 | 操作 | 调用要点 |
|---|---|---|
| 确认素材规格 | `video.inspect` | 返回容器时长、编码尺寸、校正旋转与像素比例后的显示尺寸、帧率、编码与首条音轨采样率 |
| 定位硬切 | `video.scenes` | 返回含时间与分数的 `cuts` 及连续 `ranges`。检测过多时调高 `threshold` |
| 审片分镜表 | `video.contact_sheet` | 指定 `rows`、`columns`、`tile_width`，可加 `start`、`end`。返回 PNG 和各格中心的目标采样秒数 |
| 截取封面 | `video.frame` | 用 `time` 指定秒数，可按 `width` 等比缩放，默认取第一帧 |
| 截取片段 | `video.trim` | 指定 `start`、`end`，可用 `mute` 去掉音轨 |
| 动画配乐、替换音轨或混入旁白 | `video.soundtrack` | 传入 `src` 和 `audio`，默认替换，`mode` 设为 `mix` 可保留原声。短音轨补静音，长音轨裁到画面末尾 |
| 裁切、旋转、横转竖 | `video.reframe` | 指定目标 `width` 和 `height`。先按 `crop` 裁切，再顺时针旋转、镜像、缩放 |
| 多片段剪接 | `video.join` | `clips` 按播放顺序排列，支持分段入出点、速率和静音。返回 `timeline` 中的实际剪辑起止秒数 |
| 快慢放 | `video.speed` | `factor` 在 0.125 至 8 之间。2 是二倍速，0.5 是半速。可自选输出帧率 |
| 绿幕、角标或画中画 | `video.overlay` | `src` 是底片，`layer` 是视频、PNG 或 JPEG。支持透明度、色键和可见时段 |
| 定时覆盖局部 | `video.mask` | `region` 定义固定矩形。默认纯色覆盖，可选 `blur` 和 `pixelate`。区域不会跟踪对象 |
| 调色 | `video.grade` | 可组合 `warm`、`cool`、`film`、`mono` 之一与亮度、对比度、饱和度、伽马微调 |
| 修复老素材 | `video.restore` | 先去隔行，再做时空降噪与亮度锐化。去隔行默认关闭，降噪和锐化可各自设为 0 关闭 |
| 手持稳像 | `video.stabilize` | 默认优先双遍 `vidstab`，构建未包含它时使用 `deshake`。结果返回实际使用的 `method` |
| 一次编码交付 | `video.export` | 同时支持入出点、画幅 `layout`、调色 `grade`、音画淡入淡出和 `profile` |

## 可执行工作流

将对应素材放进输入工作区，按需修改 JSON 中的文件名。示例里的文件名代表用户自己的素材。

| 配方 | 输入 | 结果 |
|---|---|---|
| [先审片](../examples/video/review.json) | `input.mp4` | 读取规格、列出镜头区间、输出 4×3 分镜表 |
| [剪成竖版](../examples/video/vertical.json) | `input.mp4` 至少 0.5 秒 | 一次编码生成 720×1280、30 fps 竖版 MP4，另存封面，并复核规格 |
| [两机位拼接](../examples/video/montage.json) | `a.mp4` 和 `b.mp4` 各至少 1 秒 | 从第一段的 0.25 秒开剪，第二段加速并静音，重叠 6 帧，生成分镜表 |
| [绿幕合成](../examples/video/green_screen.json) | `background.mp4` 和 `green.mp4` 各至少 0.5 秒 | 键出标准绿色并从合成结果截帧，便于检查边缘 |
| [动画配乐](../examples/video/animated_score.json) | 动图 `reel.webp`、背景乐 `music.wav`、旁白 `voice.wav` | 24 fps 动画转 MP4，旁白触发背景乐闪避，合成音画并复核音轨 |

只需要剪切、调色、改画幅并导出时，推荐用单个 `video.export` 减少反复编码。下面的参数从 3 秒剪到 9 秒，把主体偏左的横版视频裁成正方形，同时处理首尾音量。

```json
{
  "src": "input.mp4",
  "start": 3,
  "end": 9,
  "layout": {"width": 1080, "height": 1080, "mode": "cover", "x": 0.35},
  "grade": {"preset": "warm", "contrast": 1.05, "saturation": 0.95},
  "fade_in": 0.2,
  "fade_out": 0.4,
  "profile": "h264"
}
```

## 给现有视频配乐

调用 `video.soundtrack` 时，传入 `{"src":"dailies.mp4","audio":"music.wav"}` 即可生成配乐成片。工作流中可直接传 `{"src":"$dailies.video","audio":"$score.audio"}` 连接 `animation.to_video` 与 `sound.duck` 或 `sound.mix`。

下面的混音参数将原声音量降低 6 dB，在视频的第 1 秒开始加入配乐。配乐从音频第 2 秒起用，最多取到第 12 秒，若画面提前结束则在实际播放末尾淡出。

```json
{
  "src": "input.mp4",
  "audio": "music.wav",
  "mode": "mix",
  "original_db": -6,
  "gain_db": -8,
  "delay": 1,
  "audio_start": 2,
  "audio_end": 12,
  "fade_in": 0.2,
  "fade_out": 0.4
}
```

新音轨支持声音模块接受的本地素材，包括 WAV、FLAC、MP3、M4A、Opus，最长两小时。只有新音轨受入出点及淡入淡出控制。原片无声时，混音模式直接加入新音轨。淡入和淡出总时长须在实际使用的音频范围内。输出音轨使用 48 kHz 双声道 AAC。

配乐以画面流的最后显示时间为准。操作通过 FFmpeg [framecrc 的包时间戳与持续时间](https://ffmpeg.org/ffmpeg-formats.html#framecrc)计算结束位置，合成后再次核对画面时长及复制的视频包数量。`video_duration` 为画面时长，`audio_start_time` 和 `audio_end_time` 为新音轨在片中的实际播放区间，均以秒计。`video_copied` 表明是否直接复制压缩画面。AAC 解码器可能在尾部额外输出不足一个编码帧的静音采样。

## 时间、画面与音轨

- 起止点统一按素材起点计秒，包含开始时刻，排除结束时刻。省略时取素材头尾。输出帧数受所选帧率限制。时长从 FFmpeg 输出的容器信息读取，精度为百分之一秒。可变帧率、带有长静音尾段及时间戳异常的文件应复核切点。
- `video.join` 的每个片段都能传 `src`、`start`、`end`、`factor`、`mute`。先按速率换算帧数，再减去各段重叠帧数。默认 `cut` 硬切。非硬切的首尾片段必须长于一次转场，中间片段至少覆盖两次转场。默认 30 fps，宽高一并省略时按第一段显示尺寸对齐到偶数像素。
- 使用第一条非封面视频流和第一条音轨。输出音轨统一为 48 kHz 双声道。拼接中无声或单独静音的片段按帧数补静音，所有片段都无声时不生成音轨。变速使用分级 `atempo` 保持音高，慢放以重复帧补齐时长。极端倍速可能产生听感变化。
- `contain` 保留画面全貌并补边，`cover` 居中裁去超出的部分。对齐参数 `x` 和 `y` 控制可移动范围，0 为左或上，1 为右或下。裁切和遮罩矩形使用自动转正后的显示像素坐标，形式为 `{"x":20,"y":10,"width":120,"height":60}`。对含任意角度旋转矩阵的素材建议先导出转正副本。
- 叠加只保留底片声音。静态图层持续至 `end`，动态前景播放到自身结束或 `end` 中较早者。`scale` 约束前景相对于底片的最大宽高。绿幕容差 `similarity` 越大，抠除颜色范围越广。`blend` 控制边缘软化，实际拍摄的绿幕宜按样片调参。
- 镜头检测以相邻画面差异为依据。闪光可能误报，缓慢叠化可能漏报。`truncated` 为真时，最后区间包含尚未细分的余片。分镜表按行从左到右排列，时间表表示各格目标时刻，实际帧取决于源帧时间戳。
- 固定矩形无法跟随运动。若需隐藏信息，优先纯色覆盖并逐帧检查范围、进出时间和音轨。模糊或像素化仅作画面效果。稳像可能裁掉边缘，双遍模式使用临时运动文件并在结束时清理。

## 编码与边界

| `profile` | 视频 | 音频 | 用途 |
|---|---|---|---|
| `h264` | MP4，libx264，CRF 18，8 位 4:2:0，快速起播 | AAC 192 kb/s | 常规播放与分享 |
| `vp9` | WebM，libvpx-vp9，CRF 29，8 位 4:2:0 | Opus 160 kb/s | WebM 交付 |
| `prores_hq` | MOV，ProRes 422 HQ，10 位 4:2:2 | PCM 24 位 | 剪辑中间文件，预留足够磁盘空间 |

`video.join` 和 `video.export` 可选择编码配置。`video.soundtrack` 直接复制 H.264、HEVC、MPEG-4、AV1 或 VP9 视频流至 MP4，ProRes 复制至 MOV，其他编码转为 H.264。其余视频操作生成 H.264 MP4。调色流程面向 SDR。高位深输出不会补回源素材已经损失的细节。多音轨、字幕、章节及原始标签未随成片复制。

视频输入仅接受工作区内的 MP4、M4V、MOV、MKV、WebM 和 AVI。叠加前景还可使用 PNG 和 JPEG。文件头与扩展名必须匹配，每个视频输入最多 16 GiB、4 小时、16,777,216 像素，最长边 8192 像素，最高 240 fps。限制单个输出视频 8 GiB，单次 FFmpeg 渲染 15 分钟。拼接支持 2 至 12 段，所有输入像素总数和目标画幅乘片段数均限制在 4800 万。长片可分段完成。

运行过程固定输入解复用器，只允许本地文件协议，禁用 MOV 外部引用。调用参数中没有自定义命令、滤镜表达式、网络地址、播放列表或用户指定的输出路径。使用 `ctx.tool("ffmpeg")`，无需 FFprobe。

## 验证与依据

在模块根目录运行 `python -X utf8 -m unittest tests.test_video -v`。测试临时生成彩色画面、带声和静音片段、旋转矩阵、音轨延迟及局部色块，检查实际解码后的像素、音频振幅、音高、时长、画幅、转场和边界输入。

转场前统一帧率、时间基和画幅的依据见 FFmpeg 的 [xfade 说明](https://ffmpeg.org/ffmpeg-filters.html#xfade)。音轨按采样数交叉淡化和补齐的细节见 [acrossfade](https://ffmpeg.org/ffmpeg-filters.html#acrossfade) 与 [apad](https://ffmpeg.org/ffmpeg-filters.html#apad)。双遍稳像参照 [vidstabdetect](https://ffmpeg.org/ffmpeg-filters.html#vidstabdetect) 和 [vidstabtransform](https://ffmpeg.org/ffmpeg-filters.html#vidstabtransform)。本地输入与流映射参照 [协议限制](https://ffmpeg.org/ffmpeg-protocols.html#Protocol-Options)、[容器选项](https://ffmpeg.org/ffmpeg-formats.html#Format-Options) 和 [FFmpeg 命令行文档](https://ffmpeg.org/ffmpeg.html)。
