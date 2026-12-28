# 离线配音与自动字幕

已有台词时，用 `speech.synthesize` 生成配音和逐行字幕。已有实拍视频或录音时，用 `speech.transcribe` 识别对白。已有字幕时，用 `speech.dub` 把对白放到指定的时间轴上。三条路径都返回 SRT、WebVTT、纯文稿和时间码 JSON，后续可直接接 `post.subtitle_read`、`post.subtitle_qc` 和 `post.subtitle_burn`。

## 在 Windows 上试跑

从工作台程序目录运行。把 `$project` 设为需要保存成品的本地项目文件夹。每次运行会创建独立的 `AIWB-output` 子目录。

```powershell
$project = (Get-Location).Path
.\wb.cmd --pretty run speech.voices --workspace $project
.\wb.cmd --pretty flow .\examples\speech\zh.flow.json --workspace $project
.\wb.cmd --pretty flow .\examples\speech\en.flow.json --workspace $project
.\wb.cmd --pretty flow .\examples\speech\dub.flow.json --workspace $project
```

中英文示例各自需要对应语言的桌面语音，以及本地 Whisper 资源和工作台的 FFmpeg、pysubs2。示例先合成旁白，随后只把音频文件和语言代码交给识别器，最后用字幕模块读回结果。第三份示例按中文时间码生成 8 秒配音，无需 Whisper。所有示例都无需样片、麦克风、密钥或联网授权。

| 本机实测 | 合成音频时长 | Whisper 识别出的两条字幕 |
| --- | --- | --- |
| Microsoft Huihui Desktop，普通话 | 6.144 秒 | 0.000–2.840 秒「早上好,欢迎来到北京。」和 3.780–5.540 秒「今天天气很好。」 |
| Microsoft Zira Desktop，美式英语 | 4.739 秒 | 0.000–2.840 秒 “The sun is rising over the city.” 和 2.840–3.840 秒 “A new day begins.” |

这些是本机原创短句的运行记录。真实访谈、环境噪声和其他语音包会产生不同结果。示例流程直接生成可播放的 WAV 和可编辑字幕，工作台不播放声音。

## 给片段配旁白

将下列内容保存为 UTF-8 文件 `voice.json`，再运行 `.\wb.cmd --pretty run speech.synthesize --params .\voice.json --workspace $project`。

```json
{
  "language": "zh",
  "text": "雨停了。\n巷子里的第一盏灯，刚刚亮起。",
  "pause_ms": 350,
  "rate": -1,
  "volume": 90
}
```

- `speech.voices` 列出本机已启用的 Microsoft SAPI 桌面语音。可用返回的精确 `name` 设置 `voice`。如同时指定语言，两者必须匹配。未指定语音时，`auto` 对含汉字的脚本选中文，其余选英文。日语等请明确设置语言并检查可用语音。
- `text` 为纯文本，空行忽略。每个非空行单独合成，字幕时间按各行实际音频采样数计算，包含语音引擎本身的停顿。行间另加 `pause_ms` 毫秒静音。最多 12000 个字符、200 个非空行，每行最多 2048 个字符。语速范围为 −10 至 10，音量范围为 1 至 100。
- `audio` 是单声道、24 kHz、16 位 PCM 的 `narration.wav`。`language` 是可传给下一步的语言代码，`culture` 包含地区。仅调用本机所装的语音，不提供声音克隆、录音或在线配音。

## 按现有字幕时间码配音

可直接运行 [八秒定时配音示例](../examples/speech/dub.flow.json)。本机测试中，第一条约 3.42 秒的配音经约 1.23 倍加速后放入 0.5–3.3 秒的时段，第二条按原速从 4.2 秒开始。成品为 192000 个采样点的 8 秒单声道 WAV，开头、对白间隔和片尾均已检查静音。字幕质检返回 0 个问题。

已有 SRT、WebVTT 或 ASS 时，在工作流中先读取字幕，再把 `cues` 传给 `speech.dub`。下面的工作流适合已确认不超过 100 条字幕的素材。将 `dialogue.srt` 换成项目中的实际文件名。

```json
{
  "steps": [
    {"id": "lines", "op": "post.subtitle_read", "params": {"src": "dialogue.srt", "limit": 100}},
    {"id": "dub", "op": "speech.dub", "params": {
      "cues": "$lines.cues", "language": "zh", "max_speedup": 1.6
    }}
  ]
}
```

- 每次 1 至 100 条字幕，合计最多 12000 字符，按时间排序，不可重叠。一个任务使用同一种语音。双语字幕请先选定要朗读的那种语言。有多页时先检查 `post.subtitle_read` 的 `more`，每次通过 `first` 和 `limit` 读取一页。各页生成的 WAV 保留从零开始的完整时间轴，可对齐到同一原点后混音。
- `duration_ms` 默认为最后一条字幕的结束时间。若要补齐到片尾，传入整片时长，最多 4 小时。未被对白占用的位置用静音填充。语音太长时用 FFmpeg 调整语速，`max_speedup` 范围为 1 至 2，默认 1.6。超出上限时操作会报出条号和所需时长，便于精简台词、修改 `rate` 或延长字幕。
- `audio` 指向 `dub.wav`，`adjusted` 为加速过的条数，`timing` 指向 `timing.json`，可逐条检查原声长度、加速倍数、实际音频结束点及计划时段。此操作生成可单独混音的配音轨，原始视频保持不变。

## 给已有素材自动上字幕

例如把 `interview.mp4` 放到项目中。把以下 JSON 保存为 `asr.json`，运行 `.\wb.cmd --pretty run speech.transcribe --params .\asr.json --workspace $project`。

```json
{
  "src": "interview.mp4",
  "language": "zh",
  "audio_track": 0,
  "start_ms": 45000,
  "duration_ms": 60000,
  "threads": 4
}
```

本例识别第一条音轨，从第 45 秒开始提取 60 秒，字幕保留原片时间轴。处理整段时移除 `start_ms` 和 `duration_ms`。独立片段需要从零开始计时时，可让 `post.subtitle_retime` 再平移 −45000 毫秒。

- 支持 WAV、MP3、FLAC、AAC、OGG、Opus、AIFF、M4A、MP4、MOV、M4V、MKV、MKA、WebM、AVI。输入限项目中的本地文件，最大 32 GiB。音轨从 0 开始计数，最多 32 条流，拒绝播放列表。FFmpeg 固定解封装格式，禁用 MOV 外部引用，按时间戳补齐迟到音轨的开头，转换为 16 kHz 单声道 PCM。
- `language` 默认 `auto`。有明确语种时建议直接指定，如 `zh`、`en`、`ja`。长片的自动检测在首个有字幕的分块后沿用该语种。多语言访谈可按片段分别指定语言。`translate_to_english` 为 `true` 时直接生成英文译稿，`source_language` 保留源语种。单次只输出一种文稿。
- 单次最多 4 小时，可从 0 至 4 小时内任选起点。超限时分段处理。长录音每约十分钟寻找一次低音量切点，分块边界可能截断词句。使用 1 至 8 个 CPU 线程，默认 4。单次解码限 15 分钟，每个推理分块限 30 分钟。处理四小时录音需预留约 600 MB 临时磁盘空间。
- 识别器给出分段估计时间。背景音乐、方言、专名、重叠讲话与长静音都可能造成错字、漏字或凭空出现的文字。交片前请核对内容及时间，尤其是翻译结果。纯数字静音或无有效字幕时返回错误。每份字幕限 10000 条、2 MiB。

| 输出字段 | 文件或含义 |
| --- | --- |
| `subtitle` | UTF-8 的 `captions.srt`，工作流中可引用 `$asr.subtitle` |
| `vtt` | 网页字幕 `captions.vtt` |
| `segments` | `segments.json`，每项有 `start_ms`、`end_ms`、`text` |
| `transcript` | `transcript.txt`，一行一条，无时间码 |
| `duration_ms` | 生成或解码的音频时长，最后一条字幕允许提前结束 |
| `count` | 有效字幕条数 |

## 完整包与轻量包

完整包保留 `resources/speech/`。推理文件合计 65,218,793 字节。轻量包可以省略 `ggml-base-q5_1.bin` 和 `win-x64/`，仍能列出语音并生成旁白与同步字幕。恢复时从同版完整包复制整个资源目录，运行 `.\wb.cmd describe speech.transcribe` 检查依赖。语音文件和 Windows 组件由本机提供。

完整包转写前只将清单中的模型与七个程序文件复制到本次任务的临时目录，并逐一核对 SHA-256。传给上游程序的输入、模型、结果均为固定的相对文件名，兼容中文路径。任务结束清理临时文件。程序不会自动下载模型，也不会上传音视频。输出及文稿保留在项目目录中。

## 版本、来源与核验

- [whisper.cpp v1.9.6 发布页](https://github.com/ggml-org/whisper.cpp/releases/tag/v1.9.6) 指向 [b5907 构建](https://github.com/ggml-org/whisper.cpp/releases/tag/b5907)。本包采用这个 Windows x64 CPU 构建，提交为 `5eaee0cc9024eb9e9a99469199920c8b7f5cb9ec`。先依据 [GitHub 资产记录](https://api.github.com/repos/ggml-org/whisper.cpp/releases/tags/b5907) 校验原始压缩包，再挑选 CLI、运行库和三档 CPU 实现。命令行选项可参阅 [官方 CLI 文档](https://github.com/ggml-org/whisper.cpp/blob/b5907/examples/cli/README.md)。
- [多语言 base Q5_1 模型及 SHA-256](https://huggingface.co/ggerganov/whisper.cpp/blob/5359861c739e955e79d9a303bcbc70fb988958b1/ggml-base-q5_1.bin) 来自 ggerganov 的 Whisper 转换权重库。参见 [OpenAI Whisper 许可说明](https://github.com/openai/whisper#license)。
- [Windows System.Speech 文档](https://learn.microsoft.com/en-us/dotnet/api/system.speech.synthesis.speechsynthesizer?view=netframework-4.8.1) 说明本地语音枚举、选择和 WAV 输出。[FFmpeg 音频重采样文档](https://ffmpeg.org/ffmpeg-resampler.html) 解释首帧时间与音画同步处理。[atempo 滤镜文档](https://ffmpeg.org/ffmpeg-filters.html#atempo) 说明变速范围与采样处理。
- [资源清单](../resources/speech/SOURCES.json) 列有字节数、哈希值、固定来源和压缩包成员。资源目录同时保留 Whisper、ggml、miniaudio 和 stb_vorbis 的许可文本。测试可在工作台程序目录运行 `python -X utf8 -m unittest tests.test_speech -v`。测试只使用临时合成素材。
