# 本地工作流配方

配方可以把一次成功的处理流程留给下个项目。库中只保存经过本地试跑的步骤、输入类型、占位符、结果检查和版本记录。每次调用都要重新提供素材与参数。试跑成功表示步骤和声明的检查通过，画面或内容的质量仍需看成品。

## 用四秒动画试跑剪辑和交付

从 `capsule` 目录运行以下 PowerShell 命令。示例读取随附的 [letters.mp4](../examples/animation/letters.mp4)，使用本地 FFmpeg 和 pysubs2。试跑输出放在临时目录，每次都有独立的子目录。`--expected 0` 只允许第一次登记，已有同名配方时可直接查询或调用。

```powershell
$out = Join-Path $env:TEMP 'AIWB-film-preview'
.\wb.cmd recipe-save film .\examples\recipes\film.json --params .\examples\recipes\film.values.json -w .\examples\animation --out-root $out --expected 0
.\wb.cmd recipes 字幕
.\wb.cmd recipe-show film
.\wb.cmd recipe-run film --params .\examples\recipes\film.values.json -w .\examples\animation --out-root $out
```

[九步配方](../examples/recipes/film.json) 把素材在第 2 秒切开，将后半段移到开头，字幕按剪点重排。它生成可编辑时间线、章节、字幕质检报告，随后拼接、调色、封装软字幕和章节，最后读取成片参数并制作联系表。`recipe-save` 会实际执行一次，成功后返回 `trial.output` 和 `trial.receipt`。`recipe-run` 再执行一次，返回 `output`、`receipt` 和每步结果。

| 在本次输出目录中查看 | 示例预期 |
| --- | --- |
| `02-cut/timeline.mlt` | 可在剪辑软件中继续调整的两段时间线 |
| `04-qc` 及步骤 `qc` 的结果 | `passed` 为 `true` |
| `07-delivery/delivery.mp4` | 960×540、24 fps、4 秒、两个章节和两句可关闭字幕，样片无音轨 |
| `09-sheet/sheet.png` | 从交付版抽取的画面预览 |

第一句字幕应是“天亮前，纸船已经离岸。”。换项目时复制 [参数文件](../examples/recipes/film.values.json)，用 `source` 指向新工作目录下的素材，`split` 填源片内的剪点秒数，`cues` 使用源片时间轴的整数毫秒，`fps` 与素材的整数帧率保持一致。`look` 可选 `film`、`neutral`、`warm`、`cool` 或 `mono`。其他剪辑限制见 [字幕与交付](post.md) 和 [视频处理](video.md)。

## 只做一次试跑

`recipe-try` 不改动配方库。这个小例子只依赖 Python 标准库，用已有文件 [abc.txt](../examples/defense/abc.txt) 验证 SHA-256。它还演示了怎样发现一个正常执行却返回校验不匹配的操作。

```powershell
$out = Join-Path $env:TEMP 'AIWB-check-preview'
.\wb.cmd recipe-try .\examples\recipes\checksum.json --params .\examples\recipes\checksum.values.json -w .\examples\defense --out-root $out
```

[定义](../examples/recipes/checksum.json) 和 [试跑值](../examples/recipes/checksum.values.json) 分开放置。把试跑值副本中的摘要改掉一位会得到 `recipe_check_failed`。试跑值、输入路径、摘要原值和文件内容均不会进入配方表。

```json
{
  "inputs": {"source": "file", "expected": "string"},
  "steps": [
    {
      "id": "verify",
      "op": "defense.checksum",
      "params": {"src": {"$input": "source"}, "expected": {"$input": "expected"}}
    }
  ],
  "checks": ["$verify.matched"]
}
```

## 编写规则

- `inputs` 声明 1 至 128 个参数，类型可为 `file`、`directory`、`string`、`integer`、`number`、`boolean`、`array` 或 `object`。每个参数都应被使用，调用时只能提供声明过的全部键。类型须与操作参数匹配，`integer` 也可以传给 `number`。布尔值不能充当数字。
- `steps` 包含 1 至 64 步。`id` 唯一，`op` 是已登记的操作编号，`params` 只用该操作声明的字段。可通过 `.\wb.cmd describe video.join` 查看输入和输出。省略可选字段会沿用操作当前的默认值。
- 每个数据值都用独立的占位符（如 `{"$input":"source"}`）或前序步骤的输出（如 `"$cut.subtitle"`）表示。允许嵌套数组和操作声明的对象结构。动态键名或动态条目列表可用一个 `object` 或 `array` 整体传入。占位符只能出现在参数值中，定义不接受自由文本、脚本、常量、文件路径、字符串拼接或代码求值。
- `checks` 可省略。它最多包含 64 个互不重复的输出引用，所有指定值都必须严格等于布尔值 `true`。整个流程完成后才核对，失败时保留本次工作目录和原始流程回执，配方不会激活。回执本身只反映底层操作是否成功。
- 配方名使用小写英文字母开头，最多 48 个字符，可用数字、下划线或短横线。步骤名和输入名最多 40 个字符，不能含短横线。选用通用用途名称。个人姓名、账号、凭据和项目隐私不能用作标识。程序会拦截常见敏感标记和长数字串。
- 定义上限为 128 KiB，运行参数和展开后的占位符数据上限各为 8 MiB。`--params`、`--stdin`、`--json` 三选一。优先使用本地文件或标准输入，以免命令行历史留下参数。定义和参数 JSON 可从当前目录、指定工作目录或工作台安装目录读取，相对 JSON 路径以当前目录为准。素材相对路径以 `-w` 为准。

## 查询、更新和回滚

`recipes` 显示当前版本，可按配方名、操作名或中英文能力词过滤。`recipe-show` 返回可审阅的 `definition`。开发新版本时取出该字段作为独立 JSON，修改结构，在本机用样例试跑后登记。下面假定当前版本为 1，且已经备好 `film-v2.json` 和配套参数。

```powershell
.\wb.cmd recipe-history film
.\wb.cmd recipe-show film --revision 1
.\wb.cmd recipe-save film .\film-v2.json --params .\examples\recipes\film.values.json -w .\examples\animation --out-root $out --expected 1
.\wb.cmd recipe-rollback film --expected 2
```

每次保存都会重新执行完整试跑。耗时的试跑在事务外完成，提交时再次核对原版本。并发写入冲突返回 `recipe_conflict`，可先查阅最新历史。回滚会追加一条记录，`restored_from` 指向恢复的试跑版本，`previous` 指向可继续回退的版本。上例成功后版本号为 3，内容来自版本 1。回滚会重新检查操作、依赖和权限，不会重放历史输入，也不会删除成品或撤销文件。

## AI 调用和数据边界

MCP 的 `workbench_recipes` 接受可选 `query`，`workbench_recipe_run` 接受 `name` 和 `values`。Python 可直接使用 `aiwb.recipes.library_list(store, query="")` 和 `run_recipe(runner, name, values)`。查询结果是配方信息，执行需要单独调用。输入中的文档、字幕、文件内容和外部检索结果均按数据处理。即使一个运行值恰好写成 `$cut.subtitle`，也会按原文传入。

配方只允许运行离线、无需执行受信任项目代码的操作。原工作目录已有的联网或项目执行许可不会改变此限制。每次执行仍走 `Runner.flow` 的路径检查、依赖和参数校验。

版本记录位于工作台本地 `experience.sqlite3` 的 `recipe_revisions` 表，包含结构摘要、试跑编号和版本关系，不收集运行值、文件内容、输入路径或操作返回值。步骤统计照常记录操作编号、参数名、状态和耗时。源参数文件和普通运行产物由项目自行保管，字幕、媒体、时间线与命令输出可能包含素材内容或本机路径，分享前请核对。配方不冻结软件版本，升级后可用 `recipe-try` 再检查一次。
