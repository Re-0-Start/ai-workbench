# 提示词设计依据

以下是模板设计时查阅的公开指南。适配内容是本工作台的独立设计。模型名只选择模板，模型版本、宿主支持和工具权限均须在实际环境确认。没有向这些服务发出推理请求。查询日为 2026 年 12 月 15 日（北京时间）。

## 各模型和客户端

| 模板 ID | 采用的做法 | 公开依据 |
| --- | --- | --- |
| `universal` | 先确定能访问什么，再选择可核对的小样。用同一组验收项迭代。 | [DAIR.AI 提示工程指南](https://github.com/dair-ai/Prompt-Engineering-Guide) |
| `openai` | 直接说明交付物、约束和验收结果。要求可核查依据，无需展示内部推理。 | [OpenAI 推理模型提示建议](https://developers.openai.com/api/docs/guides/reasoning-best-practices) 和 [提示工程](https://developers.openai.com/api/docs/guides/prompt-engineering) |
| `codex` | 结合任务、项目约定、上下文和完成条件。复查修改与测试结果。 | [Codex 最佳实践](https://developers.openai.com/codex/learn/best-practices/) 和 [AGENTS.md 公开约定](https://github.com/agentsmd/agents.md) |
| `claude` | 用 XML 标签分开目标、参考资料和验收标准，资料放在目标之前。 | [Anthropic 提示最佳实践](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/claude-prompting-best-practices) |
| `gemini` | 明确标注可见材料和问题，要求把图文和音视频观察对应到具体位置。 | [Gemini 提示设计](https://ai.google.dev/gemini-api/docs/prompting-strategies) 和 [Gemini 多模态示例](https://github.com/google-gemini/cookbook) |
| `qwen` | 保留字段和类型，区分有效 JSON 与符合指定结构。工具协议由宿主处理。 | [阿里云百炼结构化输出](https://help.aliyun.com/zh/model-studio/qwen-structured-output) 和 [Qwen 函数调用](https://github.com/QwenLM/Qwen3/blob/main/docs/source/framework/function_call.md) |
| `deepseek` | 结构化任务提供 JSON 示例，检查空白、截断和字段缺失。 | [DeepSeek JSON 输出](https://api-docs.deepseek.com/guides/json_mode/) |
| `kimi` | 根据已返回结果决定后续需要补足的信息，避免把工具请求误当作执行完成。 | [Moonshot AI Kimi K2 工具调用说明](https://github.com/MoonshotAI/Kimi-K2/blob/main/docs/tool_call_guidance.md) |
| `glm` | 跟踪工具调用与返回的配对关系，区分缺失和失败。 | [智谱 Z.AI 函数调用](https://docs.z.ai/guides/capabilities/function-calling) |
| `doubao` | 对照工具定义检查参数，后继步骤等待上游结果。 | [BytePlus ModelArk Seed 聊天接口](https://docs.byteplus.com/en/docs/ModelArk/chat-api) |
| `minimax` | 依赖宿主提供的工具定义与参数类型，避免手写底层协议标记。 | [MiniMax M2.5 工具调用指南](https://github.com/MiniMax-AI/MiniMax-M2.5/blob/main/docs/tool_calling_guide.md) |
| `mistral` | 给一个可替换的短例，并说明例值不能直接作为当前结果。 | [Mistral 示例提示](https://docs.mistral.ai/inference/conversations/chat-completion/prompting) 和 [结构化输出](https://docs.mistral.ai/inference/conversations/structured-output) |
| `llama` | 提供精简用户层文本，将专有标记和工具格式留给客户端。 | [Meta Llama 3.3 格式说明](https://github.com/meta-llama/llama-models/blob/main/models/llama3_3/prompt_format.md) |
| `grok` | 将检索中遇到的链接与支撑具体主张的出处区分开。 | [Grok 引用说明](https://docs.grok.com/developers/tools/citations) |
| `copilot` | 从目标行为缩小到文件、符号与具体范例。 | [GitHub Copilot 提示工程](https://docs.github.com/en/copilot/concepts/prompting-and-context/prompt-engineering) |
| `cursor` | 搜索近似实现，使用测试或实际界面状态验证变更。 | [Cursor 智能体实践](https://cursor.com/blog/agent-best-practices) |
| `local` | 控制材料长度，保留批次进度。由模型宿主选择匹配的聊天模板。 | [Hugging Face Chat templates](https://huggingface.co/docs/transformers/chat_templating) |

## 复用与验证

- [OpenAI 结构化输出](https://developers.openai.com/api/docs/guides/structured-outputs)解释了结构约束与业务校验的分工。此处给出可移植的基础 JSON Schema，再单独检查非空值、证据和限制。具体服务支持的 Schema 子集可能不同。
- [Anthropic 交互式教程](https://github.com/anthropics/prompt-eng-interactive-tutorial)启发了可替换的短样例和失败用例。[Gemini Demo Lab](https://github.com/google-gemini/demolab)和 [OpenAI Skills](https://github.com/openai/skills)展示了按任务加载专门说明的方式。工作台只选一个场景，避免把十条流程全塞进同一提示。
- [GitHub 两组前十的阅读记录和许可线索](LICENSES.md)逐项说明本地借鉴方式。运行时 `prompt.catalog` 读取[工作台的 GitHub 快照](../../catalog/rankings/github.json)，只返回经过字段检查的候选元数据。阅读记录与快照更新分别维护。
