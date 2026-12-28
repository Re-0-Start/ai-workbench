# GitHub 阅读记录与许可线索

以下记录对应 [GitHub 分类星标榜](../../docs/rankings.md) 在 2026 年 12 月 15 日（北京时间）的 `prompts` 与 `prompt_universal` 两组候选。每组各十项，两组合计 16 个不同仓库。筛选范围和时间见[原始快照](../../catalog/rankings/github.json)。星标体现关注度，无法证明某个模板适合某项任务。阅读的是公开项目说明与许可信息，未运行仓库代码，未收录第三方提示词正文、项目代码、模型权重或数据集。

本包的中英文文字、示例、检查规则和评分表均为工作台独立编写。外部项目各自的许可不会覆盖这些原创内容。下表记录查阅时项目的自述，可作为查找原文的入口。实际引用某一文件前请核对它所在版本及适用条款。GitHub 未识别出单一 SPDX 时，快照可能显示 `NOASSERTION`，表中另列能从原文确认的信息。

## 提示词工程工具

| 位次与项目 | 看到的方法及其在本包中的用法 | 项目许可线索 |
| --- | --- | --- |
| 1 [f/prompts.chat](https://github.com/f/prompts.chat) | 以可检索场景组织提示。每个场景都有示例请求，输入与模板分开保存。 | [源码和站方内容 MIT，提示数据 CC0-1.0](https://github.com/f/prompts.chat/blob/main/LICENSE) |
| 2 [linshenkx/prompt-optimizer](https://github.com/linshenkx/prompt-optimizer) | 同一任务并列对照，固定资料前缀、输出要求和评分规则。 | [AGPL-3.0-only](https://github.com/linshenkx/prompt-optimizer/blob/develop/LICENSE) |
| 3 [langfuse/langfuse](https://github.com/langfuse/langfuse) | 把提示文字当作可追踪的版本。为每一份实际文本计算 SHA-256。 | [MIT 为主，企业目录和第三方组件另有条款](https://github.com/langfuse/langfuse/blob/main/LICENSE) |
| 4 [mlflow/mlflow](https://github.com/mlflow/mlflow) | 重用同一组样本查回归。将场景、输入和验收口径固定，改版后重新核对。 | Apache-2.0 |
| 5 [comet-ml/opik](https://github.com/comet-ml/opik) | 将结构错误与需查看原件的质量评价分别记录。 | Apache-2.0 |
| 6 [microsoft/promptflow](https://github.com/microsoft/promptflow) | 在工作流中显式声明生成和验证两步，传递上一项输出文件。 | MIT |
| 7 [rockbenben/ChatGPT-Shortcut](https://github.com/rockbenben/ChatGPT-Shortcut) | 让用户按场景和语言查找范例，保持操作 ID 跨语言一致。 | MIT |
| 8 [gepa-ai/gepa](https://github.com/gepa-ai/gepa) | 用具体失败信息改善下一版。返回可定位的检查代码，评分表要求记录差距。 | MIT |
| 9 [mufeedvh/code2prompt](https://github.com/mufeedvh/code2prompt) | 预先控制输入大小。本包统计最终文本的 Unicode 字符并标记资料截断。 | MIT |
| 10 [Helicone/helicone](https://github.com/Helicone/helicone) | 把候选名称与版本放在单独清单中，便于对照。此处只保存本地文件。 | Apache-2.0 |

## 跨模型通用提示资源

| 位次与项目 | 在本包中对应的设计选择 | 项目许可线索 |
| --- | --- | --- |
| 1 [f/prompts.chat](https://github.com/f/prompts.chat) | 独立维护可重复选择的任务与范例。 | MIT 与 CC0-1.0，范围见上表 |
| 2 [dair-ai/Prompt-Engineering-Guide](https://github.com/dair-ai/Prompt-Engineering-Guide) | 对容易混淆的结果类型给一个短示例，并注明例值需替换。 | MIT |
| 3 [linshenkx/prompt-optimizer](https://github.com/linshenkx/prompt-optimizer) | 对比时固定问题、资料和验收项，只切换模型适配。 | AGPL-3.0-only |
| 4 [brexhq/prompt-engineering](https://github.com/brexhq/prompt-engineering) | 保持输入有界，显式区分任务指令和待处理的资料。 | MIT |
| 5 [ai-boost/awesome-prompts](https://github.com/ai-boost/awesome-prompts) | 只参考资源分类。将写法、工具环境和参考资料分开。 | GitHub 显示 GPL-3.0 |
| 6 [jasontang-ai/Context-Engineering](https://github.com/jasontang-ai/Context-Engineering) | 以当前任务为中心组织上下文。可截短资料，始终保留要求和验收标准。 | MIT |
| 7 [rockbenben/ChatGPT-Shortcut](https://github.com/rockbenben/ChatGPT-Shortcut) | 同一场景可选中英文措辞。 | MIT |
| 8 [NirDiamant/Prompt_Engineering](https://github.com/NirDiamant/Prompt_Engineering) | 仅查阅公开目录中的任务示例类别。本包自行编写测试和练习。 | [自定义许可，含非商业使用限制](https://github.com/NirDiamant/Prompt_Engineering/blob/main/LICENSE) |
| 9 [mufeedvh/code2prompt](https://github.com/mufeedvh/code2prompt) | 在文件清单中记录每次渲染的实际长度，便于复现。 | MIT |
| 10 [Moonvy/OpenPromptStudio](https://github.com/Moonvy/OpenPromptStudio) | 中英文术语并列，保留原样的工具名和媒体参数。 | 未核实统一许可，仅作链接 |

[各模型官方指南及具体适配](SOURCES.md)另列。其他分类里的第三方材料只按名称、链接、星标和许可标识提供发现入口。生成阶段不会下载或执行项目内容。
