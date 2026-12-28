# textdata 依赖与再分发说明

[示例](textdata.md) · [验证状态](textdata-validation.md) · [Windows 版本和 SHA-256 固定清单](../requirements/textdata-cp313-win_amd64.txt)

本目录含 6 份示例输入和 1 个字体样本。未打包 Python、第三方库、安装包或生成的图片及 HTML。**动态验证 0/11，18 个测试方法未运行。** 下列信息来自发行记录和本地许可文本，不承诺当前可下载或可运行。

**SHA-256 的来源与核验范围**

21 项 wheel 的 SHA-256 均取自本地发行锁记录。只有 `python-barcode 0.16.1` 的 wheel 摘要经人工独立对照 PyPI 发行页，结果一致。其余 20 项未逐项与 PyPI 对照。本次未下载任何 wheel，也未从 wheel 文件重新计算 SHA-256，未验证供应链签名。

## 各操作的直接依赖

| 操作 | 发行包 |
|---|---|
| `barcode.create` | python-barcode、pillow、zxing-cpp |
| `barcode.decode` | pillow、zxing-cpp |
| `css.palette` | tinycss2、pillow |
| `data.convert` | pyyaml |
| `data.validate` | pyyaml、jsonschema、referencing |
| `font.coverage` | fonttools |
| `html.text` | beautifulsoup4 |
| `markdown.html` | markdown-it-py |
| `qr.qrcode` | qrcode、pillow、zxing-cpp |
| `qr.segno` | segno、pillow、zxing-cpp |
| `text.match` | rapidfuzz |

## 版本、来源和获取方式

清单适用于 CPython 3.13、Windows x86-64，按 `cp313-win_amd64` 的非可选依赖条件整理。链接指向对应 PyPI 发行页。实际 wheel 来源登记为 `files.pythonhosted.org`，版本与 SHA-256 也可对照仓库的 `DEPENDENCIES.json`。哈希固定的是特定发行物，不代表已经验证安装行为。

| 类型 | 发行包及版本 | 用途 | 本地许可线索 |
|---|---|---|---|
| 直接 | [beautifulsoup4 4.15.0](https://pypi.org/project/beautifulsoup4/4.15.0/) | HTML 正文提取 | MIT |
| 直接 | [fonttools 4.69.1](https://pypi.org/project/fonttools/4.69.1/) | 缺字检查 | MIT＋附加条款 |
| 直接 | [jsonschema 4.26.0](https://pypi.org/project/jsonschema/4.26.0/) | 本地数据校验 | MIT |
| 直接 | [markdown-it-py 4.3.0](https://pypi.org/project/markdown-it-py/4.3.0/) | Markdown 排版 | MIT＋附加声明 |
| 直接 | [pillow 13.0.0](https://pypi.org/project/pillow/13.0.0/) | 图像读写和绘制 | MIT-CMU＋附加条款 |
| 直接 | [python-barcode 0.16.1](https://pypi.org/project/python-barcode/0.16.1/) | 条形码编码 | MIT＋字体另计 |
| 直接 | [pyyaml 6.0.4](https://pypi.org/project/pyyaml/6.0.4/) | YAML 解析和转换 | MIT |
| 直接 | [qrcode 8.2](https://pypi.org/project/qrcode/8.2/) | 二维码编码 | BSD |
| 直接 | [rapidfuzz 3.14.7](https://pypi.org/project/rapidfuzz/3.14.7/) | 近似文本匹配 | MIT |
| 直接 | [referencing 0.37.0](https://pypi.org/project/referencing/0.37.0/) | 本地模式注册表 | MIT |
| 直接 | [segno 1.6.6](https://pypi.org/project/segno/1.6.6/) | 二维码编码 | BSD |
| 直接 | [tinycss2 1.5.1](https://pypi.org/project/tinycss2/1.5.1/) | CSS 解析 | BSD |
| 直接 | [zxing-cpp 3.2.2](https://pypi.org/project/zxing-cpp/3.2.2/) | 二维码及条码回读 | Apache-2.0 |
| 间接 | [attrs 26.1.0](https://pypi.org/project/attrs/26.1.0/) | 属性支持 | MIT |
| 间接 | [colorama 0.4.6](https://pypi.org/project/colorama/0.4.6/) | qrcode 在 Windows 的依赖 | BSD |
| 间接 | [jsonschema-specifications 2025.9.1](https://pypi.org/project/jsonschema-specifications/2025.9.1/) | JSON Schema 规则资源 | MIT |
| 间接 | [mdurl 0.1.2](https://pypi.org/project/mdurl/0.1.2/) | Markdown 地址解析 | MIT |
| 间接 | [rpds-py 2026.9.1](https://pypi.org/project/rpds-py/2026.9.1/) | 注册表数据结构 | MIT |
| 间接 | [soupsieve 4.1.5](https://pypi.org/project/soupsieve/4.1.5/) | Beautiful Soup 选择器 | MIT |
| 间接 | [typing-extensions 4.16.0](https://pypi.org/project/typing-extensions/4.16.0/) | 类型支持 | PSF-2.0 |
| 间接 | [webencodings 0.6.1](https://pypi.org/project/webencodings/0.6.1/) | CSS 字符编码 | BSD |

在这个平台上，qrcode 引入 colorama。Segno 只在 Python 低于 3.10 时要求 importlib-metadata。referencing 自身的 typing-extensions 条件限于低于 3.13 的解释器，但 Beautiful Soup 仍需要它。未选择额外功能包。

如需另行获取依赖，请先取得联网和安装许可。使用匹配平台的独立 Python 环境，在上述版本页选择与清单哈希一致的 wheel。也可用 pip 的 `download` 子命令指定 `--only-binary=:all:`、`--require-hashes`、`-r requirements/textdata-cp313-win_amd64.txt` 和一个新的空目标目录。逐件核对 SHA-256、来源及随包许可后，再决定是否在独立环境安装。没有匹配的文件时停止，不要关闭哈希核对或改用源码构建。其他系统、架构或 Python 版本需要单独解析和审查。

## 三种字体用途

1. **缺字示例与测试。** 使用[未修改的 DejaVu Sans Mono 2.30](../examples/textdata/fonts/DejaVuSansMono.ttf)。来源为 [python-barcode v0.16.1 的文件树](https://github.com/WhyNotHugo/python-barcode/tree/v0.16.1/barcode/fonts)，路径 `barcode/fonts/DejaVuSansMono.ttf`。字体长度为 321524 字节，Git blob 为 `6bc854ddae97bf5ab2c4c19058306a2d8f96fd49`，SHA-256 为 `bfbe45fbaa14012ff2822b3fac678b89bdd655770aac196bda9ccd8ba4b31d0b`。本地文件与包内 RECORD、该标签的 Git 树条目均一致。无需将此样本安装到系统。
2. **条码文字标签。** `barcode.create` 的默认 `label=true` 使用所安装 python-barcode 的 `writer.font_path`，仍需要该发行包及其字体。若缺失，先按固定清单取得 python-barcode 0.16.1，核对 wheel 及其中的字体路径和摘要。示例目录不代替 Python 软件包。
3. **CSS 色板。** `css.palette` 调用 Pillow 的 `ImageFont.load_default(size=...)`。本地 Pillow 13.0.0 源码说明此路径使用有限字符集的 Aileron Regular，涉及 FreeType 支持。未单独提取或分发这些组件，不能套用 DejaVu 许可。

### 字体通知必须随字体保留

[DejaVu 2.30 历史许可证全文](../examples/textdata/fonts/LICENSE.txt) 来自[版本标签 version_2_30](https://github.com/dejavu-fonts/dejavu-fonts/blob/version_2_30/dejavu-fonts/LICENSE)。另保留[字体名称表中的原始许可](../examples/textdata/fonts/LICENSE.embedded.txt)。两个文本均未改写。字体名称表只列出 Bitstream 条款及 DejaVu 改动说明，历史文本还列出 Arev 字形条款。未逐字形判定来源，完整保留两组版权和许可通知。

- Bitstream 原字体受版权和商标条款约束，DejaVu 的改动标明为公有领域。来自 Arev 的字形另有 Tavmjong Bah 版权声明。
- 再分发时保留版权、商标、许可与免责声明。修改字体时按相应条款更名，避开 Bitstream、Vera、Tavmjong Bah 和 Arev 名称。不得单独出售字体副本。不得未经许可用相应名称推广。细则以附带全文为准。

## 许可边界

项目自有代码采用 MIT。第三方组件各自适用其许可。下列事项用于准备后续再分发审查，本次只附带上述字体。

- **MIT。** 分发副本或实质性部分时保留版权及许可通知和免责声明。markdown-it-py 还附有 `LICENSE.markdown-it`，Beautiful Soup 的元数据也列出 `AUTHORS`。完整保留相应附件。
- **BSD。** 表中五份包的本地文本均含保留声明和限制背书的条款。源码保留版权、条件和免责声明，二进制在文档或随附材料中重现这些通知。未经许可不得借署名方推广。原锁中部分标签只写 BSD，表中没有自行补定 SPDX 版本。
- **Apache-2.0。** 分发时附许可，保留适用权利通知，标记已修改文件，按要求保留上游 NOTICE 内容。注意专利和商标边界。
- **PSF-2.0。** 保留许可协议和版权声明，分发衍生版本时附上变更简述，遵守名称和商标限制。
- **Pillow 与 fontTools。** Pillow 主包标为 MIT-CMU，应保留版权和许可、遵守署名及名称使用条件。其许可文件还列有 FreeType、图像编解码库等多种条款。fontTools 的 `LICENSE.external` 另列 BSD、Apache、字体许可等。未核定每个原生构建包含的全部组件，不可只按主包标签分发。其他含原生代码的 wheel 也需逐件复核。未独立核验上游签名或字体之外的完整二进制授权。
