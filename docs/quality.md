# 离线代码复核

在工作台目录运行下面的命令，试用[阅读时长工具样例](../examples/quality/review.json)。六个步骤会生成一次独立的运行记录和每步的输出目录，原文件保持不动。

```powershell
.\wb.cmd --pretty flow .\examples\quality\review.json --workspace .\examples\quality
```

也可以把任务直接交给 AI。

> 请检查 src/reading.py 的 Python 3.13 规范，另存格式化副本，先核对格式化前后的公开签名，再与 previous.py 比较接口。整理 src 的导入关系，最后把 view.tsx 格式化成新文件。给我两份改动清单和需要人工确认的变化。

## 读懂样例结果

[本次实测记录](../examples/quality/evidence/run.json)包含输入文件的 SHA-256。原件在六步执行前后的摘要一致，记录里的产物路径已改成相对路径，便于离线打开。

| 操作 | 输入 | 样例结果及用法 |
| --- | --- | --- |
| `quality.ruff_check` | `{"src":"src/reading.py","profile":"review"}` | [检查报告](../examples/quality/evidence/diagnostics-quality.json)定位到导入顺序 I001 和类型注解 UP045。根据行列及规则名复核。 |
| `quality.ruff_format` | `{"src":"src/reading.py"}` | [Python 副本](../examples/quality/evidence/python-formatted.py)与[差异](../examples/quality/evidence/python-changes.diff)。仅整理布局，检查结果中的规则建议留给开发者判断。 |
| `quality.python_api_diff` | `{"baseline":"previous.py","candidate":"src/reading.py"}` | [格式化前后](../examples/quality/evidence/check_style-quality.json)公开签名一致。[与旧版比较](../examples/quality/evidence/compare-quality.json)发现新增 label，minutes 增加可选关键字参数。 |
| `quality.python_imports` | `{"project":"src"}` | [导入报告](../examples/quality/evidence/imports-quality.json)和 [DOT 文件](../examples/quality/evidence/imports-imports.dot)显示 summary 导入 reading，未发现循环。 |
| `quality.prettier` | `{"src":"view.tsx","width":80}` | [TSX 副本](../examples/quality/evidence/view-formatted.tsx)及[差异](../examples/quality/evidence/view-changes.diff)。 |

## 处理自己的项目

把 `--workspace` 指向源码根目录。下例假设其中有一个 `src` 目录，使用 PowerShell 的标准输入传递参数。

```powershell
'{"project":"src"}' | .\wb.cmd --pretty run quality.python_imports -w .\examples\quality --stdin
```

- Ruff 处理 `.py` 和 `.pyi`。默认按 Python 3.13 检查，可以用 `target` 指定 `py39` 至 `py315`。标准检查选用 E4、E7、E9、F，复核模式另加 I、B、UP、C4、SIM。检查只回传前 100 条诊断，完整条目写入报告。发现问题时 `clean` 为 `false`。仅记录规则、行列和是否有可用修复，不回显源码、修复片段或原始错误文本。
- Prettier 依据扩展名识别 JS、CJS、MJS、JSX、TS、CTS、MTS、TSX、JSON、JSONC、JSON5、CSS、SCSS、Less、Vue、HTML、HTM、Markdown、MD、YML、YAML、GraphQL、GQL。可以设置 `indent`、`single_quote`、`semi` 及 `width`。默认目标行宽分别为 Ruff 88 列、Prettier 80 列。
- 格式化在单独目录写入 `formatted.*` 和 `changes.diff`，标出增删行数。差异头使用通用文件名，供人工对照。无变化时差异文件为空。副本和差异可能包含完整代码或数据，请按原文件的保密要求保存。对来源未知的 HTML 等副本，请用文本编辑器查看。
- 导入图只分析有效模块名的 `.py` 文件，支持包内相对导入。箭头从导入方指向依赖方。环路按强连通分量分组，语法错误和无法解析的本地导入单列。遇到有错误的文件，图只覆盖能解析的部分。分类参考当前 Python 的标准库名录。条件分支、函数内的导入都计入，动态载入、运行时路径调整、包重导出可能影响实际关系。外部模块名只能辅助盘点依赖。
- 接口比较按 AST 结构检查模块和类体中直接声明的公开函数、类、方法及构造器，覆盖同步与异步、参数及默认值、注解、装饰器、基类和重复声明。报告只列名称、位置与变化字段。默认值和注解原文不会写入报告。函数体、运行时添加的成员、`__all__` 和继承解析不在比较范围。实际兼容性仍需结合测试判断。

## 依赖与边界

全部离线。随包提供 Windows x64 的 Ruff 0.17.7 和 Prettier 3.10.3，后者使用工作台配置的本机 Node.js。本次验证使用 Node.js 24.14.1。两个 AST 操作使用工作台 Python，不导入项目模块。工具经标准输入读取源码，不运行项目构建脚本，不查找项目配置或第三方插件，进程有 20 秒超时。Ruff 使用 `--isolated --no-cache --no-preview --no-respect-gitignore`。Prettier 直接调用本地包的 `format`，显式指定解析器，仅使用内置支持。源码内的忽略注释仍可能影响结果。

单文件限 UTF-8、256 KiB、10000 行，支持 UTF-8 BOM。格式化输出最多 1 MiB、20000 行。项目图最多读取 8192 个目录条目、256 个源码文件、4 MiB 源码、8192 个导入项。跳过隐藏项、链接、重解析点、缓存、依赖目录、常见构建目录及 AIWB-output。超限时可以缩小到单个包。单文件 AST 最多 100000 个节点，签名比较每版最多 4096 项，工具输出上限 8 MiB。

[分发清单](../resources/quality/manifest.json)记录项目地址、版本、包来源与文件摘要。Ruff 的 Windows wheel 经 PyPI 公布的 SHA-256 校验，仅随附程序和[许可](../resources/quality/ruff/LICENSE)。Prettier 使用[锁定包](../resources/quality/package-lock.json)，保留 [MIT 许可](../resources/quality/node_modules/prettier/LICENSE)及[第三方声明](../resources/quality/node_modules/prettier/THIRD-PARTY-NOTICES.md)。复制安装目录时一并保留 `resources/quality/node_modules/prettier` 和 `resources/quality/ruff`。

行为依据可查阅 [Ruff 命令行配置](https://docs.astral.sh/ruff/configuration/)、[Ruff 规则选择](https://docs.astral.sh/ruff/linter/)、[Prettier API](https://prettier.io/docs/api)、[Prettier 排版选项](https://prettier.io/docs/options)及 [Python AST](https://docs.python.org/3.13/library/ast.html)。
