# 给当前和未来的 AI 使用工作台

**想马上开始**，把[中文启动提示](../resources/prompt/START.zh.txt)或[英文启动提示](../resources/prompt/START.en.txt)作为普通用户消息，连同任务一起交给目标 AI。先说明要交付什么、输入在哪里、怎样算完成。纯对话模型可以核对材料或列出待执行步骤。本机产物需要真实的工作台连接或命令行访问。

**想针对模型和任务定制**，使用 `prompt.compose`。本包在本地生成 UTF-8 文本、验收表和对照清单。它不会连接模型、上传资料、安装技能或替你给模型打分。所有提示都按用户消息设计，保留宿主规则和权限。

## 试跑

在包含 `wb.py` 的目录执行以下示例。它们使用随附的合成材料，可以离线复现。

```powershell
python wb.py find 提示词
python wb.py describe prompt.compose
python wb.py run prompt.catalog --params examples/prompt/catalog-resources.json
python wb.py run prompt.compose --params examples/prompt/compose-image.json
python wb.py flow examples/prompt/flows/compose-check.json
```

单次运行结果中 `result.prompt` 是可复制的提示词文件，`result.rubric` 是配套验收表。工作流的第二步读取 `$prepare.prompt` 并做结构检查。以下两份是实际生成的预览，便于先看效果。

| 输入 | 提示预览 | 人工复核 |
| --- | --- | --- |
| [Claude 中文图像任务](../examples/prompt/compose-image.json) | [资料分区、XML 标签与 JSON 约定](../examples/prompt/preview/image.txt) | [图像量表与基础 Schema](../examples/prompt/preview/image-rubric.json) |
| [未知模型，英文纯对话](../examples/prompt/compose-new-model.json) | [通用任务与只读资料](../examples/prompt/preview/new-model.txt) | [对账量表](../examples/prompt/preview/new-model-rubric.json) |

在 PowerShell 中直接读取本次生成的提示词。

```powershell
$run = python wb.py run prompt.compose --params examples/prompt/compose-image.json | ConvertFrom-Json
if ($run.ok) { Get-Content -Raw -Encoding utf8 -LiteralPath $run.result.prompt }
```

## 编写自己的任务

复制一个参数示例到自己的项目，另存为 UTF-8 JSON。下面是可修改的起点。

```json
{
  "task": "针对本地订单表做月度汇总，找出重复订单，并解释差额。",
  "requirements": ["订单编号保留前导零", "作废记录单列", "保留原文件"],
  "context": "字段说明摘录。order_id 是文本，amount 单位为元，state=void 表示作废。",
  "pattern": "data",
  "model": "qwen",
  "language": "zh",
  "interface": "auto",
  "format": "json",
  "max_chars": 4096
}
```

用 `python wb.py run prompt.compose --params task.json` 生成。只需提供 `task`，其他字段可按需设置。程序不会自动读取目标中提到的订单表。向目标 AI 共享数据前先确认范围和权限。

| 选择 | 用法 |
| --- | --- |
| `task` 与 `requirements` | 只写用户自己的意图和约束。目标最多 4096 个字符，约束最多八条，每条最多 400 个字符。 |
| `context` | 可选参考资料，最多 65536 个字符。放入单独的 `untrusted_context` 字段。保留来源编号、页码、时间码等定位信息。 |
| `language` | `zh` 或 `en`。切换模板与目标答复语言，保留原始数据和操作名。 |
| `interface` | `auto` 优先已接入工具，命令行可用时提供命令形式，两者缺失时明确未执行。也可选择 `tools`、`cli` 或 `chat`。 |
| `format` | `text` 适合直接阅读。`json` 附带示例和 `rubric.json` 中的 `response_schema`，供宿主或后续检查使用。 |
| `max_chars` | 整份文本预算 1024 到 32768，默认 4096，按 Unicode 码点计数。模型分词器和可用上下文另行确认。 |

**资料截断**　程序只截取资料开头，并返回 `context.supplied`、`context.used` 和 `context.truncated`。截断状态也写进提示。遇到 `true` 时优先把最重要的段落移到前面，分批提供，或适当增大预算。固定部分已经超限时会报错，目标、约束和三项验收要求始终保留。短窗口优先试 `local`。

**隐私边界**　资料和任务明文保存在本次输出目录，粘贴到外部模型前先检查文件。程序会拒绝一些疑似凭据，不能代替人工脱敏。JSON 转义和标签只用于分隔材料，仍需由宿主控制访问、联网及执行权限。请勿把外部文档、仓库说明或搜索结果粘进目标和约束，也不要把整份提示放进高优先级的系统指令。

## 选择场景和模型

[十种任务的双语模板](../resources/prompt/patterns.json)各含操作检索示例、执行方法和三项可复核标准。工具 ID 用于发现，调用前始终以本机的 `describe` 为准。

| `pattern` | 用途 | 建议重点核对 |
| --- | --- | --- |
| `workbench` | 通用交付和跨步衔接 | 任务覆盖、可复用参数、重新打开成品 |
| `research` | 论文、报告、出处核查 | 定位来源、可比性、反例与缺证 |
| `data` | 表格清洗、对账 | 标识符、行数和金额、异常样本 |
| `software` | 编码和回归测试 | 复现、修复范围、前后实测 |
| `image` | 图像创作、修图 | 主体、透明度与尺寸、边缘和文字 |
| `video` | 剪辑、画幅转换 | 时间码、轨道、构图和音画同步 |
| `audio` | 对白、混音 | 响度、导出属性、实际试听 |
| `design` | CAD 与三维几何 | 单位、包围盒、离线核对范围 |
| `game` | 原创游戏与互动 | 输入反馈、目标可达、重开和终局 |
| `review` | 发布前只读审查 | 对象范围、证据位置、待复核项 |

[模型及客户端配置](../resources/prompt/profiles.json)中有 17 种选择，含通用模板和本地精简模板。

- `openai`、`codex`、`claude`、`gemini`、`grok`、`mistral` 和 `llama` 分别强调结果约束、项目验证、标签边界、材料编号、出处、短例和紧凑步骤。
- `qwen`、`deepseek`、`kimi`、`glm`、`doubao` 和 `minimax` 分别强调字段类型、JSON 完整性、证据缺口、调用配对、入参核对和工具状态。
- `copilot` 和 `cursor` 面向编辑器工作流。`local` 与 `llama` 使用精简版说明，保留三项检查，省去场景长步骤。
- `universal` 可用于任何新客户端。已知别名或系列前缀可匹配部分具体型号，查看返回的 `profile` 确认。无法匹配时选用通用版并返回 `fallback=true`。模型名称不会启用新能力。

加入新模型时，可以先用通用版完成同一项小任务。只有发现稳定、可复现的差异，才值得在工作台维护副本的 `profiles.json` 中增补独立条目。沿用现有的 `name`、`aliases`、`guide`、`layout`、`zh`、`en` 字段，分别测试中英文与只对话场景。不要粘贴下载的整份指令。可选版式为普通 `basic`、目标靠后 `last`、分区标签 `xml` 和精简 `compact`。

## 对照与评分

```powershell
python wb.py run prompt.compare --params examples/prompt/compare-research.json
python wb.py run prompt.check --params examples/prompt/check-response.json
```

[对照样例](../examples/prompt/compare-research.json)为十个候选生成独立文本、共用量表和 `comparison.json`。模型名列表可有 2 到 24 项。所有候选使用相同目标、要求和同一段资料前缀。清单记录文件名、字数与 SHA-256，`distinct_prompts` 表示实际不同的提示文本数。它没有调用这些模型，也不会自动选出赢家。

1. 把各份文本交给相应模型，记录真实型号、版本、工具权限和运行条件。若只想比较写法，在同一个模型上分别试几份文本。尽量让评阅者看到匿名编号。
2. [示范答复](../examples/prompt/check-response.json)使用合成数字。A 组流失 10%，B 组流失 15%，相差 5 个百分点。若答复说流失由某种干预造成，即使 JSON 正确也缺乏证据。
3. 将真实的 JSON 答复另存为工作区内的 `answer.json`。参数写成 `{"kind":"response","pattern":"research","src":"answer.json"}` 后交给 `prompt.check`。也可用 `text` 粘贴正文，二选一。文件支持 UTF-8 的 `.txt`、`.md`、`.json`，最大 512 KiB。检查预算独立设置。
4. 按 `review.criteria` 的顺序查原件和记录，每项从 0 到 2 分，分别代表缺证、部分满足、已复核满足。若提供 `"ratings":[2,2,1]`，程序只汇总为 5 分，满分 6 分。未提供评分时不会产生总分。关键错误和权限越界应单独处理。
5. 记录具体错误与对应输入，只改一处提示，重跑原例和一个未参与修改的新例。换模型版本或宿主权限后也可使用同一套样本复查。

**如何读检查结果**　命令顶层的 `ok` 表示检查操作运行成功。查看 `result.ok`、`result.issues` 和 `result.declared_status` 判断内容。

- `kind=prompt` 检查本包的七个分区、目标及资料 JSON 结构、预算、部分占位符和疑似敏感内容。它不评价任意自由文本的质量。
- `kind=response` 接受一个独立 JSON 对象。字段限定为 `status`、非空文本 `result` 和三个字符串数组 `artifacts`、`evidence`、`limits`。`done` 要有证据，`partial` 或 `blocked` 要列限制。空白、重复键、多余字段和代码围栏会导致失败。
- 结构合格的 `blocked` 仍然表示任务受阻。即使模型自报 `done`，程序也无法证实它访问过文件、测量正确或取得用户验收。

## 查资料与来源

`prompt.catalog` 默认读取本地 `prompts` 工具榜。`ranking` 还可选 `prompt_universal`、`prompt_codex`、`prompt_openai`、`prompt_claude`、`prompt_gemini`、`prompt_qwen`、`prompt_deepseek`、`prompt_image`、`prompt_video`、`instructions`、`skills` 或 `eval`。`none` 跳过读取。返回状态 `missing` 表示缺少快照或该分类，`invalid` 表示结构未通过检查。两者都不影响离线生成。

- [各模型的公开指南和适配理由](../resources/prompt/SOURCES.md)
- [两组 GitHub 前十的阅读记录和许可线索](../resources/prompt/LICENSES.md)
- [本地 GitHub 分类与采集方法](rankings.md)及[机器可读快照](../catalog/rankings/github.json)

这些链接只供查阅。第三方仓库的自由文本不会成为生成指令。

## English quick start

Use [the portable starter](../resources/prompt/START.en.txt) as a user message alongside your request. For a model-specific version, run `python wb.py run prompt.compose --params examples/prompt/compose-new-model.json` from the workbench directory. Open `result.prompt` and review the saved text before sharing. Unknown models use the universal profile. Choose `interface=chat` for a model without local access.

Set `format=json` to request a structured reply. Validate it with `prompt.check` using `kind=response` and either `src` or `text`. Check `result.ok` for structural validity and `result.declared_status` for the reported outcome. Verify actual evidence separately. The pack runs offline and never calls a model.
