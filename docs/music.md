# 原创配乐、拟音和 MIDI 制作

先听 [《潮线》十秒片头](../examples/music/title.mp3)、[加入转场与片名重音的版本](../examples/music/mixed.mp3) 和 [四秒半拟音小景](../examples/music/sfx.mp3)。[多轨乐谱](../examples/music/title.mid) 可直接导入支持标准 MIDI 文件的数字音频工作站。三段试听都由本包合成，使用正弦振荡器、包络、滤波噪声和短房间响应，未使用现成录音、外部曲库或采样包。

## 先跑一次完整片头

在工作台目录打开 PowerShell，执行下面的命令。默认输出到当前工作区的 `AIWB-output` 新目录。也可传入 `-w` 选定项目目录。

```powershell
.\wb.cmd flow .\examples\music\title.flow.json
```

这套[片头工作流](../examples/music/title.flow.json)在 24 fps 下创作 240 帧的 D 小调乐段，导出五个 WAV 分轨、立体声总谱、标准 MIDI 和 JSON 时间表。第 143 帧开始上升音，第 165 帧开始由左向右的转场，第 180 帧落片名。三层音效独立保存，再交给 `sound.mix` 和 `sound.analyze` 混录、测量。可以把片名位置统一改到新帧号，再调整转场和上升音的起点。

| 片段位置 | 音乐安排 | 48 kHz 采样点 |
| --- | --- | ---: |
| 第 0 帧，0 秒 | Dmadd9，柔和琴键引出主题 | 0 |
| 第 60 帧，2.5 秒 | Bbmaj7，主题应答 | 120000 |
| 第 120 帧，5 秒 | Gm9，旋律上行 | 240000 |
| 第 180 帧，7.5 秒 | Dmadd9，片名重音和尾响 | 360000 |
| 第 240 帧，10 秒 | 成品结束，此点不计入音频 | 480000 |

在随附运行环境实测，这个示例为 96 BPM、4 小节、66 个音符。读回 MIDI 有 1 条指挥轨和 5 条乐器轨，未配对音符为 0。WAV 各分轨以相同增益相加，与原总混的最大差为 2 个 24 位量化单位。纯配乐测得 −17.23 LUFS、−3.00 dBTP，加入音效并按工作流调整增益后为 −18.55 LUFS、−3.62 dBTP。以上数字来自无损 WAV。MP3 供快速试听，同步剪辑用 WAV。

## 独立调用

| 操作 | 适合交给 AI 的任务 | 主要返回值 |
| --- | --- | --- |
| `music.score` | [原创片头](../examples/music/title.json)、[无缝循环背景乐](../examples/music/loop.json)、对白下的铺底乐 | `audio`、`midi`、`sheet`、`stems`、`bpm`、`bar_count` |
| `music.sequence` | 按[明确写出的音符](../examples/music/sequence.json)制作短乐句、自定义旋律和鼓点 | `audio`、`midi`、`sheet`、`stems` |
| `music.sfx` | 在[指定画面帧](../examples/music/sfx.json)生成拟音、界面提示音、动态声像转场 | `audio`、`sheet`、`event_count`、`mix_gain_db` |
| `music.inspect` | 读取本地 MIDI 的音域、音符力度、速度变化、轨道与拍号，检查未配对事件 | `report`、`tracks`、`tempos`、`meters`、`note_count`、`unpaired` |
| `music.render_midi` | 将本地 MIDI 转成合成器试听和乐器分轨，移调后复核节奏 | `audio`、`sheet`、`stems` |
| `music.analyze` | 从 WAV 估计 BPM、大小调候选和剪辑卡点 | `report`、`bpm`、`periodicity`、`key_candidates`、`beat_count` |

```powershell
.\wb.cmd run music.score --params .\examples\music\title.json
.\wb.cmd run music.score --params .\examples\music\loop.json
.\wb.cmd run music.sequence --params .\examples\music\sequence.json
.\wb.cmd run music.sfx --params .\examples\music\sfx.json
.\wb.cmd describe music.render_midi
```

工作流中可直接用 `$score.audio` 和 `$score.midi` 引用前一步的产物。让 AI 在已有项目中继续处理时，可以这样描述。

> 做 16 秒、25 帧每秒的纪录片背景音乐，用 F 大调、柔和琴键，关闭主题声部，保留分轨。让第 225 帧的镜头切换有一次轻柔的左向右转场。对白用 voice.wav，旁白开口时自动压低音乐。再检查最终响度和真峰值。

这类任务可串联 `music.score`、`music.sfx`、[对白闪避与混音](sound.md) 以及最终响度测量。所有 `music.*` 操作离线运行。读 MIDI 只需 Python，音频运算使用工作台内置 NumPy。完整片头流程中的 `sound.*` 步骤另用本地 FFmpeg。

## 作曲与编配

画面长度可选 `length_frames` 搭配 `fps`，或直接指定 `duration_s`。帧号从 0 开始。支持 `24000/1001`、`30000/1001` 和 `60000/1001` 等有理帧率。每个落点从绝对帧号直接换算到最近的采样点。每段最多 120 秒，自动配乐最短 1.2 秒，默认 12 秒。单个重音用 `hits` 数组中的帧号表示，最多 64 个。重音标记对应声源起点，声音峰值会因包络稍晚出现。

- `style` 可选 `cinematic` 宽幅弦乐与打击、`felt` 柔和琴键、`pulse` 电子律动或 `suspense` 稀疏悬疑。调整 `energy` 控制密度和力度，`space` 控制空间声，范围均为 0 到 1。同一运行环境中相同参数和 `seed` 可复现。更换种子会改变动机、分解和弦、力度和细微时差。
- `form` 选择 `title` 在末小节收束，`underscore` 默认关闭主题声部，`loop` 把跨越结尾的音符尾音和混响绕回开头。可用 `melody` 单独开关主题。循环示例长 8.008 秒，240 帧、30000/1001 fps，共 384384 个采样点。直接首尾拼接 WAV 即可。
- 采用 4/4 拍。省略 `bpm` 时优先匹配画面内的完整乐句并返回实际速度。指定 40 到 200 BPM 时保持速度，画面可截在小节中间。循环需整小节，拿不准时可省略 `bpm`。共用画面长度优先，以免逐小节舍入导致时间漂移。
- `key` 填音名，如 `D`、`F#`、`Bb`。`mode` 取 `major` 或 `minor`。提供 `chords` 时用给定和弦，每小节一个，用完循环，不自动改写末和弦。支持大三和弦和后缀 `m 7 maj7 m7 sus2 sus4 add9 madd9 6 m6 9 maj9 m9 dim m7b5`。四声部按各声部移动距离和低音区间距选择排列，九和弦可省略五音。JSON 中的 `bars` 记录实际排列。
- `music.sequence` 的每个事件用 `part`、`beat`、`beats`、`pitch` 和可选 `velocity` 描述。第一个四分音符从 `beat=0` 开始，`beats` 是持续拍数。MIDI 音高 60 为中央 C，69 对应 A4，力度 1 到 127，默认 84。同声部同音高的事件应避免重叠。省略总时长会在最后的音符结束后留下 0.75 秒。

乐器声部有 `keys` 琴键、`strings` 弦乐、`bass` 低音、`motif` 钟琴主题和 `drums` 打击。鼓组可用 36 底鼓、38 军鼓、41 低鼓重音、42 踩镲、49 镲片。设置 `stems=true` 可把各活动声部渲染为起点与长度一致的 WAV，`stems` 返回声部到文件的映射。所有分轨共用总混增益，包含各自的空间声。需要干声设 `space=0`。总混和分轨均为 48 kHz、双声道、24 位整数 PCM。默认 `peak_dbfs=-3` 按采样峰值限制，交付前可用 `sound.analyze` 另测真峰值。

## 拟音与界面声

每个事件至少提供 `frame` 和 `sound`。可选 `duration_s` 覆盖该音效的默认长度，`semitones` 上下改变一个八度以内的音高和噪声色彩，`gain_db` 设置相对电平。`pan` 和 `pan_end` 从 −1 左到 1 右，省略终点时保持固定。多个音效可以重叠，合成后仅在超过峰值上限时统一衰减。若指定总时长，会在片尾短淡出超出的事件，在时间表标注 `trimmed`。若省略总时长，成品延伸至最后一个音效结束。

| 类别 | 可用的 `sound` |
| --- | --- |
| 镜头转场 | `whoosh` 扫过、`riser` 上升、`impact` 下沉重音 |
| 界面与通知 | `click` 点击、`confirm` 确认、`error` 错误、`chime` 钟声 |
| 环境与动作 | `footstep` 单次脚步、`knock` 敲击、`page` 翻页、`rain` 雨声 |

每次最多 256 个音效，单个 0.025 到 12 秒，累计合成时间最多 240 秒。长雨声可通过有重叠的多段事件设计。

## 导入乐谱与估测节拍

本地文件用 `src` 指向工作区中的 `.mid` 或 `.midi`。读取 SMF 0/1 的 PPQ 时间、运行状态、跨轨速度图与力度为零的关音事件。报告内轨道索引从 0 开始，通道号为 1 到 16，节目号为 0 到 127。合成器按节目号近似映射到上述五类声部，第 10 通道用于打击乐。`transpose` 可移调 ±24 个半音，鼓组保持原样。`tail_s` 可延长尾音 0 到 5 秒。

MIDI 复听主要反映音符和时值。外部软音源音色、踏板、弯音、控制器自动化和系统专用消息不会重建。导出的 MIDI 为格式 1、960 PPQ，带速度、拍号、和弦和重音标记。MIDI 作曲事件按 tick 取整，画面同步以 WAV 和 JSON 中的采样点为准。检查器限制 2 MiB、64 轨、65536 个事件、8192 个音符。合成支持最多 4096 个音符，手写 `music.sequence` 参数可传 2048 个事件。单音最长 16 秒，累计音符时长最多 1200 秒。未配对音符会在报告中计数，需修正后再合成。

`music.analyze` 读取 0.1 到 120 秒、8 到 96 kHz、16/24/32 位单声道或立体声整数 PCM WAV，文件最多 96 MiB。其他格式可先用 `sound.extract`。程序从单声道频谱峰值估计音级分布，按模板相关度返回最多三个调性候选。节拍由频谱正向变化的周期性估计。报告中的 `beats` 是拟合的固定速度网格，`onsets` 是实际检测到的起音，两者均含采样点、秒数和最近画面帧。`periodicity` 是归一化自相关值，调性 `correlation` 是模板相关系数。两项均不表示命中概率。

本例从 WAV 估测出 D 小调和约 95.92 BPM，MIDI 记录为 96 BPM。自由速度、弱节拍、复节奏、调性模糊或频繁转调的素材可能误判，也可能出现半速或倍速。可用 `min_bpm` 和 `max_bpm` 缩小候选范围。证据不足时速度为 `null`，调性候选可为空。

## 验证与技术依据

`python -X utf8 -m unittest tests.test_music -v` 在临时目录中生成音频和乐谱，检查帧率换算、分轨重合、主频、循环边界、声像、节拍与调性估测、MIDI 变速和不完整文件处理。测试依赖内置 NumPy，无需联网或连接播放设备。

标准 MIDI 组织与通道消息参考 MIDI Association 的 [Standard MIDI Files](https://midi.org/standard-midi-files)、[消息表](https://midi.org/expanded-midi-1-0-messages-list) 和 [General MIDI Level 1](https://midi.org/general-midi-level-1)。二进制块和运行状态细节对照 [MIDI Field Guide](https://midi.to/docs/smf/)。节奏分析思路参考 [librosa 频谱通量](https://librosa.org/doc/1.0.1/api/generated/librosa.onset.onset_strength.html)与[节奏特征](https://librosa.org/doc/dev/api/feature_rhythm)。音级与调性思路参考 Essentia 的 [HPCP](https://essentia.upf.edu/reference/std_HPCP.html) 和 [Key](https://essentia.upf.edu/reference/std_Key.html)。本包自行实现计算和调性权重，不依赖这些分析库。
