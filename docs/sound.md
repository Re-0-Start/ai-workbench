# 影视声音与动画同步

可以直接让 AI 调用 `sound.*` 处理工作区里的音频或视频。输入保留在原位，每一步写入单独的运行目录。`audio` 是生成文件的路径，`duration_s` 是以秒表示的音频时间线长度。整套流程可离线使用。`sound.cues` 只需 Python，其余操作由工作台提供的本地 FFmpeg 执行。

## 用 96 帧动画练习声音同步

[提示点参数](../examples/sound/cues.json) 可以独立试用，无需素材。把这个 JSON 对象交给 `sound.cues`，会得到 `cues.wav` 和 `cues.json`。帧率取 `24000/1001`，第一帧是第 0 帧。整段长 4.004 秒，共 192192 个采样点。每个位置均从绝对帧号独立换算，避免逐帧舍入累积误差。

| 画面 | 帧号 | 音轨位置（秒） | 48 kHz 采样点 |
| --- | ---: | ---: | ---: |
| 起跳 | 12 | 0.5005 | 24024 |
| 最高点 | 24 | 1.0010 | 48048 |
| 落地 | 36 | 1.5015 | 72072 |
| 定格 | 72 | 3.0030 | 144144 |

将临时提示音轨与画面第一帧对齐，核对动作后将它静音。最终混音只使用旁白、音乐和拟音。提示点文件里的 `time_s` 可直接用于 `at_s`。重合的提示音共用一份防削波增益，实际调整量记录在 `mix_gain_db`。末帧附近的提示音止于画面末尾。

例如，可以这样交代 AI 处理同一段动画。

> 生成 96 帧、24000/1001 帧率的临时提示音轨。用工作区里的 voice.wav 做对白清理，从第 12 帧开始旁白，旁白出现时自动压低 music.wav。把 hit.wav 对齐第 36 帧落地，位置稍偏右。保留 24 位中间文件，最终交付 48 kHz 立体声 WAV。检查综合响度 −16 LUFS、真峰值不高于 −1.5 dBTP、响度范围不超过 11 LU，并列出未通过的项目。

下面每份 JSON 都是对应操作的参数对象。原始文件名可替换成自己的素材。`dialogue.wav`、`duck.wav`、`mix.wav` 和 `normalize.wav` 分别代表前一步返回的 `audio` 路径，串联时传入实际路径。示例假设背景音乐正好 4.004 秒，其他片段在画面结束前播放完毕。

| 操作及参数 | 处理方式 | 核对要点 |
| --- | --- | --- |
| [`sound.dialogue`](../examples/sound/dialogue.json) | 75 Hz 高通、轻量降噪、低中频削减、清晰度提升、压缩和双遍响度处理 | 保留齿音与呼吸的自然感。确有工频嗡声时再把 `hum_hz` 设为 50 或 60 |
| [`sound.duck`](../examples/sound/duck.json) | 以旁白为控制信号压低音乐，起点为 0.5005 秒 | 起音太迟可减小 `attack_ms`。音乐忽强忽弱可增大 `release_ms` |
| [`sound.mix`](../examples/sound/mix.json) | 1.5015 秒放入落地声，`pan` 设为 0.15，尾部淡出 | 混音长度由最后结束的轨道决定。过长的素材可以设置 `end_s` |
| [`sound.normalize`](../examples/sound/normalize.json) | 双遍测量与渲染，重新解码交付文件核对结果 | 查看 `after`、`checks` 及 `within_target`。目标取值是示例，可按项目要求调整 |
| [`sound.analyze`](../examples/sound/analyze.json) | 输出响度、真峰值、静音起止点和持续时间 | 结合画面判断停顿是否合理。完整区间保存在 `report` 指向的 JSON 文件 |

## 常用操作

| 操作 | 输入和控制 | 结果 |
| --- | --- | --- |
| `sound.extract` | `src` 可为含多条音轨的视频。`stream` 按音轨从 0 编号 | 提取并转码选中的音轨，可用于配音、粗剪、听写前处理 |
| `sound.trim` | `start_s` 至 `end_s`，含入点且不含出点。`fade_in_s`、`fade_out_s` 和 `gain_db` 在裁剪后生效 | 支持 `tri` 线性、`qsin` 四分之一正弦、`hsin` 半正弦淡化 |
| `sound.denoise` | 用 `reduction_db`、`noise_floor_db` 和 `track_noise` 调节频谱降噪 | 将 `residue` 设为 `true` 可单独试听移除的成分。若能听清台词，可减小降噪量 |
| `sound.equalize` | `bands` 包含 1 至 10 段，每段设置 `hz`、`gain_db` 和可选 `q` | 例如在 280 Hz 附近减 2 dB，Q 值 1.1。按素材情况调整 |
| `sound.join` | `parts` 顺序列出 2 至 12 个文件，`crossfade_s` 设置相邻重叠时长 | 0 表示硬切。中间素材要容得下两段交叉淡化 |
| `sound.retime` | `speed` 为 0.25 至 4，`semitones` 为 −12 至 12 | 速度和音高独立控制，结果对齐目标时长。极端比例可能产生拉伸痕迹 |

`sound.mix` 支持 2 至 12 个轨道对象。单轨可使用 `sound.trim` 的裁剪和淡化参数，另有 `at_s` 设置时间线起点，`pan` 调节立体声左右平衡。−1 只保留左侧，+1 只保留右侧。`sound.duck` 与 `sound.join` 默认读取各素材的第一条音轨，需要其他音轨时先用 `sound.extract`。`sound.duck` 需要独立的旁白和配乐素材，已混合的成品需另备分轨。

## 交付与复测

默认输出 48 kHz、双声道、16 位 WAV。`format` 可设为 `wav16`、`wav24`、`flac`、`mp3`、`m4a` 或 `opus`。`channels` 支持 1 或 2。`sample_rate` 支持 16000、44100 和 48000 Hz，Opus 只接受 48000 Hz。中间文件推荐 `wav24` 或 `flac`。有损编码可能引入尾部填充和真峰值变化，严格同步时优先用 WAV。分析保留单声道或立体声，多声道素材下混分析。剪辑以选中音轨解码的首个样本为时间零点，项目中的画面起始偏移需要另行计入。

`sound.normalize` 和 `sound.dialogue` 的第一遍测量目标声道布局下的综合响度、真峰值、响度范围与门限。对白清理先发生，`before` 反映进入响度处理前的信号。若综合响度达到或超过 0 LUFS，会先预衰减并重新测量，以满足滤镜的参数范围。预衰减量记录在 `pre_gain_db`，渲染阶段应用相同的增益。

第二遍传入实测值，由 FFmpeg 在可行时使用线性增益，必要时切换到动态处理，`mode` 记录实际方式。处理完成后重新解码输出文件。发现超峰或响度偏差较大时，最多从源素材再渲染一次，并记录 `adjustment_db`。结果以最后一次解码测量的 `after` 为准。

`checks.loudness` 表示综合响度误差不超过 0.5 LU，`checks.peak` 表示真峰值未越过上限，`checks.lra` 表示响度范围未超过目标值。三项同时通过才会返回 `within_target=true`。这些检查采用工作台的项目阈值。素材动态过大、目标互相制约或有损编码都可能使结果未通过，建议查看失败项并试听。静音或过短素材的不可测量值在分析报告中为 `null`，响度处理会给出错误说明。

## 范围与验证

- 输入支持 WAV、AIFF、FLAC、MP3、Ogg/Opus、AAC、M4A、MP4、MOV、MKV、WebM、AVI 等本地媒体。会核对文件头、固定解复用器、限定本地文件协议并禁用 MOV 外部轨道引用。拒绝 URL、网络共享路径、播放列表、外部滤镜文本和自定义输出路径。
- 单个输入最多 16 GiB，输入与成品音频各不超过 2 小时。每次 FFmpeg 调用限时 15 分钟。临时提示音轨最长 30 分钟，最多 1024 个提示点。分析响应至多内联 500 个静音区间，完整结果保存在报告中。
- `python -X utf8 -m unittest tests.test_sound -v` 使用临时生成的音频和视频验证数值、时序、格式转换、拒绝非法输入和整套示例。测试优先查找工作台自带的 FFmpeg，随后查找当前进程的 PATH。没有本地 FFmpeg 时，媒体集成测试会明确跳过。

## 技术依据

双遍测量参数和线性模式的可用条件参考 [FFmpeg loudnorm](https://ffmpeg.org/ffmpeg-filters.html#loudnorm)。静音门限和区间取自 [silencedetect](https://ffmpeg.org/ffmpeg-filters.html#silencedetect)。配乐闪避使用 [sidechaincompress](https://ffmpeg.org/ffmpeg-filters.html#sidechaincompress)，变速分段依据 [atempo](https://ffmpeg.org/ffmpeg-filters.html#atempo)。

降噪参数参考 [afftdn](https://ffmpeg.org/ffmpeg-filters.html#afftdn)。在 48 kHz 的处理链中，根据 [FFmpeg 的窗口与步进实现](https://github.com/FFmpeg/FFmpeg/blob/n7.1/libavfilter/af_afftdn.c) 补偿 1200 个采样点的延迟，并通过带脉冲的合成噪声验证对齐。输入约束参考 [FFmpeg 协议白名单](https://ffmpeg.org/ffmpeg-protocols.html#Protocol-Options) 和 [MOV 解复用器选项](https://ffmpeg.org/ffmpeg-formats.html#mov_002fmp4_002f3gp)。
