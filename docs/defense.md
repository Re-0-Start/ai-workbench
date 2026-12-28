# 防御性软件分析

这组工具只读取你指定的本地文件。它们不会安装依赖、启动被分析程序、运行项目脚本、连接外部服务或查找漏洞。调用方提供工作区内的文件路径，工作台负责分配输出目录。所有工具仅需 Python 3.11+ 标准库。

## 用随附样本验证

将 [examples/defense](../examples/defense/) 的内容复制到一个临时输入工作区，保留 `previous` 子目录。以下每行可独立调用。所有样本均为自建数据。`abc.txt` 恰好含三个字节，没有换行。`header.bin` 只有 64 字节的 ELF 文件头，没有机器指令。

| 工具 | 参数 | 样本结果 |
| --- | --- | --- |
| `defense.sbom` | `{"src":"package-lock.json"}` | 3 个组件，跳过 0 条，`sbom` 为清单路径 |
| `defense.sbom_diff` | `{"src":"package-lock.json","baseline":"previous/package-lock.json"}` | 新增、移除、变更、不变各 1 个包 |
| `defense.licenses` | `{"src":"package-lock.json","allowed":["MIT","Apache-2.0"]}` | 1 个匹配、1 个缺失、1 个待复核 |
| `defense.checksum` | `{"src":"abc.txt","expected":"ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"}` | `matched=true`，SHA-256 |
| `defense.binary_info` | `{"src":"header.bin"}` | ELF，x86_64，64 位，小端 |
| `defense.sarif` | `{"src":"quality.sarif","threshold":"warning"}` | 3 条记录，其中 1 条达到阈值，`passed=false` |
| `defense.policy` | `{"src":"policy.json","fail_on_warning":true}` | 3 项成功、1 项警告，严格模式下 `passed=false` |
| `defense.logs` | `{"src":"events.log"}` | 共 4 行，第 2、3 行需关注 |

在工作台根目录运行 `python -X utf8 -m unittest tests.test_defense -v` 可离线验证这八组示例及边界情况。测试在独立临时目录运行。

## 发布前核对

1. 用 `defense.checksum` 比较发行方另行提供的摘要。输入必须是 64、96 或 128 位十六进制字符串，按长度选择 SHA-256、SHA-384 或 SHA-512。返回的 `digest` 是实测值。摘要匹配只能说明内容与参考值一致。算法由 [Python hashlib](https://docs.python.org/3/library/hashlib.html) 提供。
2. 用 `defense.binary_info` 检查目标平台。查看 `architectures` 中的 `cpu`、`bits`、`endian` 和 `kind`。通用 Mach-O 文件会列出多个架构，最多 64 个。未知 CPU 保留数值标识 `machine`。工具只解析文件头，不验证签名、全部结构或可运行性。字段依据 [Microsoft PE 规范](https://learn.microsoft.com/en-us/windows/win32/debug/pe-format)、[ELF 文件头](https://gabi.xinuos.com/elf/02-eheader.html)、[ELF 机器编号](https://gabi.xinuos.com/elf/a-emachine.html)、Apple 的 [Mach-O 文件头](https://raw.githubusercontent.com/apple-oss-distributions/xnu/main/EXTERNAL_HEADERS/mach-o/loader.h)、[架构编号](https://raw.githubusercontent.com/apple-oss-distributions/xnu/main/osfmk/mach/machine.h) 和 [通用文件布局](https://raw.githubusercontent.com/apple-oss-distributions/cctools/main/include/mach-o/fat.h)。
3. 运行 `defense.sbom`，先检查 `skipped`。若大于 0，请回到原始文件核对缺失的依赖，保留摘要和清单两份结果。随后用 `defense.sbom_diff` 比较新旧锁文件，或把前一步的 `sbom` 路径作为 `src` 提交。比较按包生态与名称分组，逐个比较版本集合和许可声明。`report` 指向包含 `before` 与 `after` 的 JSON。多版本共存时，某一版本增减记作该包的一次变更。
4. 用 `defense.licenses` 检查声明。`allowed` 逐条区分大小写、匹配完整字符串。样本的 `(MIT OR ISC)` 不会因单独允许 MIT 就自动匹配。多个不同声明或未命中允许列表的包列入 `review`。没有可识别声明的包列入 `unknown`。省略允许列表时，单一声明列入 `declared`。该工具不判断许可证兼容性，也不读取许可正文或远程链接。

### 清单覆盖范围

| 输入 | 实际读取范围 |
| --- | --- |
| [npm 锁文件](https://docs.npmjs.com/cli/v11/configuring-npm/package-lock-json/) | v1 的嵌套 dependencies，v2 和 v3 的 packages。跳过根记录、链接和缺少固定版本的条目，其中根记录不计入 skipped。 |
| [requirements*.txt 或 .in](https://pip.pypa.io/en/stable/reference/requirements-file-format/) | 只读 `包名==固定版本`，支持 extras、续行、注释和哈希选项。忽略条件标记，所有条件分支一起计入。拒绝展开引用文件、变量及远程地址。[Python 包名标准化](https://packaging.python.org/en/latest/specifications/name-normalization/) 用于去重。 |
| [Pipfile.lock](https://pipenv.pypa.io/en/latest/pipfile.html)、[pylock.toml](https://packaging.python.org/en/latest/specifications/pylock-toml/)、[uv.lock](https://docs.astral.sh/uv/concepts/projects/layout/)、[poetry.lock](https://python-poetry.org/docs/libraries/) | Pipfile 的 default 和 develop 固定版本、pylock 的 packages、uv 与 Poetry 的 package 数组。 |
| [Cargo.lock](https://doc.rust-lang.org/cargo/guide/cargo-toml-vs-cargo-lock.html) | 逐条读取 package，可能包括项目本身。 |
| [CycloneDX JSON](https://cyclonedx.org/docs/1.6/json/) | 读取 1.4 至 1.7 共用的 components 及嵌套组件，只识别 npm、pypi、cargo 的 PURL 前缀。其余作为 generic 处理。仅提取名称、组、固定版本和可识别的许可证声明。 |
| [package.json](https://docs.npmjs.com/cli/v11/configuring-npm/package-json/)、[pyproject.toml](https://packaging.python.org/en/latest/specifications/pyproject-toml/)、[Cargo.toml](https://doc.rust-lang.org/cargo/reference/manifest.html) | 仅 `defense.licenses` 接受，只读取项目自身声明。动态版本或缺失版本在报告中为 `null`。 |

输出采用 [CycloneDX 1.6 JSON](https://raw.githubusercontent.com/CycloneDX/specification/master/schema/bom-1.6.schema.json) 的扁平组件列表。组件按生态、包名和版本合并，`duplicates` 统计重复次数。包标识符参考 [npm](https://raw.githubusercontent.com/package-url/purl-spec/main/types/npm-definition.json)、[PyPI](https://raw.githubusercontent.com/package-url/purl-spec/main/types/pypi-definition.json) 和 [Cargo](https://raw.githubusercontent.com/package-url/purl-spec/main/types/cargo-definition.json) 的 PURL 定义。输入必须包含可识别的包名与版本。含 URL、路径、范围、星号、非标准名称或不支持的组名的记录可能被跳过。许可声明保存为名称，不验证 SPDX 编号。生成结果不包含依赖边、安装状态、下载位置、原始报告内容或许可证全文。清单仍含内部包名和版本，分享前需自行核对。

## 读取已有报告

- `defense.sarif` 读取带内联结果的 [SARIF 2.1.0](https://docs.oasis-open.org/sarif/sarif/v2.1.0/os/sarif-v2.1.0-os.html)。优先采用记录级别，缺失时依次查看指定调用的配置、主工具规则默认值和 warning。只统计 fail 类结果。基线标记 absent、已明确接受的抑制、非失败项各自计数。待审核的抑制继续计入。阈值由低至高为 note、warning、error，默认为 error。无运行记录、缺少内联结果、引用外部属性、调用失败或工具错误时，`incomplete=true` 且不会通过。扩展工具规则需明确级别。工具不加载外部引用。
- `defense.policy` 汇总 [Conftest JSON 数组](https://www.conftest.dev/options/#json) 的成功、警告、失败、例外和跳过数，字段参见 [Conftest 结果结构](https://raw.githubusercontent.com/open-policy-agent/conftest/master/output/result.go)。存在失败、没有执行任何有效检查，或启用严格模式时存在警告，均会返回 `passed=false`。例外和跳过单列。不会解释策略代码。
- `defense.logs` 逐行读取 UTF-8 文本。每行以左花括号开头时按 JSON 对象解析，读取 level、severity 或 levelname 以及 status_code、http_status 或 status。其他行尝试在前 160 个字符内识别首个级别词，在前 8192 个字符内识别常见 HTTP 状态。文本识别可能误判正文。损坏的 JSON 行计入 `malformed`，空行单列。error、critical、4xx、5xx 均需关注，同一行只计一次。

三种报告只输出固定类别、计数、状态和位置，不复制消息、文件名、URL、请求、账号或代码。位置从 1 开始，最多列出前 100 项，总计仍覆盖全部已读取记录。请回到本地原件查看相应的运行与结果序号、策略分组或日志行号。调用成功表示完成了解析。自动化流程应另行核对 `passed`、`incomplete`、`matched` 等业务字段。

## 资源限制

锁文件和报告每份上限 12 MiB，拒绝重复 JSON 键。单个记录数组、清单总记录数及 SARIF 结果总数上限均为 50,000。日志上限 64 MiB、100 万行、每行 1 MiB。摘要和二进制头读取支持最大 8 GiB 文件。超过限制时应分批提供独立完整的输入。
