# 字幕、剪辑交换与章节交付

这组操作适合让 AI 先读对白和时间码，再校对、调整剪辑、交付带字幕的成片。所有处理都在本机完成。每次运行都会创建新目录，原始视频和字幕保持原样。

## 试跑两条工作流

在工作台的 `capsule` 目录运行。把 `./workspace\短片` 换成已有的本地项目目录。

```powershell
.\wb.cmd flow .\examples\post\captions.flow.json --workspace "./workspace\短片"
.\wb.cmd flow .\examples\post\rough_cut.flow.json --workspace "./workspace\短片"
```

[双语字幕示例](../examples/post/captions.flow.json) 自带两句对白，无需视频。它用两对同步点修正时差，追加已提供的英文译文，输出带样式的 ASS 和网页用 VTT，再读回核对。两句对白应从 420 毫秒开始，到 6120 毫秒结束。质检的 `passed` 应为 `true`。

[倒叙剪辑示例](../examples/post/rough_cut.flow.json) 需要项目目录中有一段名为 `source.mp4` 的 25 fps 视频，时长至少两秒。示例先放第二秒，再放第一秒，字幕随画面重排。结果中应先出现“灯亮了。”，一秒后出现“按下开关。”。它会生成可编辑时间线、带开关的字幕轨和章节版 MP4、烧录字幕版 MP4。两部成片均来自同一次预览剪辑。

可以直接这样交代 AI。

> 先分页读取 dialogue.srt，逐句给出英译。把确认过的译文追加为第二行，保留原始时间码。检查重叠、每秒字符数和片尾越界。请给我一份双语 ASS、一份可关闭字幕的 MP4 和一份字幕直接显示在画面上的 MP4，列出仍需人工判断的字幕序号。

## 操作索引

| 操作 | 输入和关键参数 | 可继续使用的结果 |
| --- | --- | --- |
| `post.subtitle_write` | `cues` 内每项含 `start_ms`、`end_ms`、`text`。用实际换行分隔双语 | `subtitle`、`count`、`duration_ms` |
| `post.subtitle_read` | `src` 为字幕，`first` 从 1 编号，`limit` 最多 100 | 原始顺序的 `cues`，每条含 `index`。`more` 表示还有下一页 |
| `post.subtitle_convert` | `format` 为 `srt`、`vtt` 或 `ass`。`edits` 按原始 `index` 指定 `start_ms`、`end_ms` 或 `text`，文本模式 `mode` 可为 `replace`、`append`、`prepend` | 修订时码、校对稿或双语字幕。译文由调用者提供 |
| `post.subtitle_retime` | `speed`、`offset_ms`，或一对 `anchors`。可设 `limit_ms` | 新字幕、整条删去的 `dropped` 和截短的 `clipped` 数量 |
| `post.subtitle_qc` | `src`，可指定 `media_duration_ms` 与阅读阈值 | `passed`、`counts`、`issues` 和完整 `report` 文件 |
| `post.timeline` | `clips` 列表。每项有 `src` 和可选的 `start`、`end`、`subtitle`、`label` | MLT、FCPXML、EDL、逐帧清单、章节及剪辑后字幕 |
| `post.chapters` | `duration_ms` 与 `chapters`。每章含 `start_ms`、`title` | `metadata` 为 FFmetadata 文件，另有 `vtt` 和人读的 `markers` 时间表 |
| `post.mux` | `src` 为视频。`subtitle`、`chapters` 至少提供一项。`language` 可设为 `zho`、`eng` 等三字母代码 | 复制音视频码流的 MP4，软字幕为 mov_text |
| `post.subtitle_burn` | 视频 `src`、字幕 `subtitle` 和可选的 `style` | 重新编码的 H.264 MP4、渲染用 ASS |

## 字幕校时和质检

字幕时间与章节时间使用整数毫秒，含起点、不含终点。字幕操作的 `duration_ms` 是最后一句的结束时刻。导出按入点稳定排序。读入和质检保留原始序号，便于定位乱序和修订。ASS 在写出时四舍五入到 10 毫秒，舍入后时长为零会报错。

例如，若第 1 条与第 2 条重叠，可以将以下参数传给 `post.subtitle_convert`，只改两条的相邻边界。随后用新输出再做一次质检。若只要导出某一页，可直接把 `post.subtitle_read` 的 `cues` 传给 `post.subtitle_write`，序号会重新生成。

```json
{
  "src": "dialogue.srt",
  "edits": [
    {"index": 1, "end_ms": 1000},
    {"index": 2, "start_ms": 1150}
  ]
}
```

- 当视频变为 1.25 倍速并延后 200 毫秒时，设置 `speed=1.25`、`offset_ms=200`。每个新时刻等于原时刻除以倍速，再加偏移。
- 当片头和片尾的误差不同时，使用两个同步点，每个点含 `source_ms` 与 `target_ms`。两列均须递增。整个字幕轨按两点确定的线性关系换算，点外继续延伸。此模式与非默认倍速、偏移互斥。
- 默认遇到负时间或越过 `limit_ms` 会停止。设 `clip=true` 才会裁切到允许区间。至少要留下一个有效时间段。
- 默认阈值为最短 700 毫秒、最长 7000 毫秒、间隔至少 80 毫秒、每行 42 个字符、最多两行和每秒 17 个非空白字符。它们是可调的项目参数。中文可按交付要求降低 `max_chars` 与 `max_cps`。字数按 NFC 归一化后的 Unicode 码点估算，双语合计。
- 报告包含 `empty`、`invalid_time`、`out_of_order`、`past_end`、`overlap`、`gap`、`short`、`long`、`line_length`、`line_count`、`speed`。`gap` 表示间隔过短。完整明细在 JSON 文件，响应只列前 100 项。质检发现问题时仍返回报告，后续工作流可继续执行。

导入支持 UTF-8 含可选 BOM，也可显式指定 `encoding=gb18030` 或带 BOM 的 `utf-16`。导出统一使用 UTF-8。只交换可见对白和时间，忽略 ASS 注释、绘图、字体附件、项目引用及覆盖样式，忽略 WebVTT 提示标识、定位和样式区块。ASS 需使用标准 Events 字段顺序。保留源文件用于后续精调。写 ASS 或烧录时可设置 `style.font`、`size`、`color`、`outline`、`margin`、`position`。字号和边距以 1080 行画布为基准。默认微软雅黑，实际字形由本机字体决定。纯文本中的花括号和 ASS 换行控制符会在写 ASS 时被拒绝。

## 从粗剪到交付

1. `post.timeline` 的片段入点和出点用**秒**表示，均相对源文件开头，按最近帧取整。省略出点则取片尾。素材应为同一恒定帧率，可用 24、25、30、50、60、24000/1001、30000/1001 或 60000/1001。按首条视频的显示尺寸建立项目，也可成对提供偶数 `width`、`height`。变帧率、画面与音轨时长明显不同或混合帧率素材应先用 `video.export` 整理。帧数按容器时长和标称帧率估算，剪辑前请检查素材末帧。
2. 每段的 `subtitle` 指向该源文件的整轨字幕。跨剪点的字幕会在剪点截断，重复使用同一镜头会带入同段字幕。`cue_count` 为零时，`subtitle` 返回空字符串。`label` 同时生成镜头标记和章节名称。
3. `manifest` 中的源入出点和记录入出点均按第 0 帧开始，出点不含尾帧。MLT 导出时出点减一。FCPXML 1.10 使用有理秒数。CMX 风格 EDL 仅交换单轨画面硬切，使用从零开始的非丢帧时间码和八字符卷号。高帧率和 UTF-8 文件名在旧版 EDL 导入器中可能需要另行转换。没有读取摄像机原始时间码，也没有合成转场或多轨效果。
4. MLT 和 FCPXML 都记录本机素材的绝对路径，媒体仍在原处。跨机器移动时需同时带上媒体并在编辑器中重新链接。对外分享前请核对路径隐私。若使用 `video.join` 生成预览，可把 `join_clips` 作为输入，指定相同的整数帧率和硬切。该预览操作一次接受 2 至 12 段，并有限制总像素数。分数帧率可直接用编辑器按交换文件渲染。
5. 章节必须从零开始、严格递增，最后一章延伸到视频结束。`post.mux` 和烧录都选第一路有效视频及可选的第一路音频。原有字幕、章节和其他流不随输出自动保留。软字幕要求时间不重叠，素材编码须兼容 MP4，推荐 H.264 与 AAC。烧录使用带 libass 的 FFmpeg，文字永久写到画面上。有声素材的音轨会转为 AAC 立体声。

## 边界和复测

字幕文件最多 2 MiB、10000 条，每条最多 2048 字符，时间上限为 9 小时 59 分 59.990 秒。时间线最多 200 段、32 个不同视频、32 个不同字幕文件、总长 4 小时。章节最多 500 个。媒体操作沿用视频模块的本地文件检查、固定解复用格式和执行时间限制。拒绝网络地址、外部项目和自定义命令。不会读取或改写已有的剪辑项目。

`python -X utf8 -m unittest tests.test_post -v` 会在临时目录中生成测试片段，核对字幕时刻、两条完整工作流、封装前后的音视频码流散列、字幕出现时和消失后的像素。有本机 `melt` 时还会实际渲染 MLT，检查总帧数、切点前后画面和音轨。没有可用的媒体工具时相应测试会明确跳过。示例 FCPXML 已按 Apple 1.10 DTD 验证结构，尚未在 Final Cut Pro 图形界面导入验收。

## 格式依据

字幕时标、ASS 事件和样式使用 [pysubs2 API](https://pysubs2.readthedocs.io/en/latest/api-reference.html)。网页字幕与章节遵循 [W3C WebVTT](https://www.w3.org/TR/webvtt1/) 的文本片段和时间结构。渲染与章节转义参考 [FFmpeg ASS 滤镜](https://ffmpeg.org/ffmpeg-filters.html#ass) 和 [FFmetadata 格式](https://ffmpeg.org/ffmpeg-formats.html#Metadata-1)。

Shotcut 项目依据 [MLT XML 文档](https://www.mltframework.org/docs/mltxml/)、[Shotcut 项目标记约定](https://www.shotcut.org/notes/mltxml-annotations/) 及[当前播放列表标识定义](https://github.com/mltframework/shotcut/blob/master/src/shotcut_mlt_properties.h)。剪辑交换参考 Apple 的 [FCPXML 1.10 DTD](https://developer.apple.com/documentation/professional-video-applications/document-type-definition)、[时间属性](https://developer.apple.com/documentation/professional-video-applications/timing-attributes)、[项目和素材示例](https://developer.apple.com/documentation/professional-video-applications/describing-final-cut-pro-items-in-fcpxml) 与 [OpenTimelineIO 的 CMX 3600 适配器](https://opentimelineio.readthedocs.io/en/v0.15/api/python/opentimelineio.adapters.cmx_3600.html)。
