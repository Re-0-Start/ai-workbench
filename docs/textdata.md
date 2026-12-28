# 二维码、标签与离线文稿

[春日集市工作流](../examples/textdata/field-kit.json) 包含 13 个步骤。[二维码参数](../examples/textdata/qr.json) 可单独查看。**动态验证 0/11，18 个测试方法未运行。** 下面说明输入及预期行为。参见[验证状态](textdata-validation.md)与[依赖准备](textdata-dependencies.md)。

### 阅读示例

1. 以仓库根目录为相对路径起点。`items` 读取[备货数据](../examples/textdata/items.yaml)，`check` 对照[字段规则](../examples/textdata/items.schema.json)检查转换结果。`names` 展示候选名称的模糊匹配，分数仅供人工复核。
2. `page` 和 `plain` 使用[原始文稿](../examples/textdata/article.md)及上一步的输出。`colors` 读取[样式表](../examples/textdata/theme.css)。仓库不提供生成的 HTML、二维码、条码或色板图片。
3. `font` 检查[随示例提供的等宽字体](../examples/textdata/fonts/DejaVuSansMono.ttf)。字体版本为 DejaVu Sans Mono 2.30，供缺字分析和对应测试读取，无需安装。许可及版权见[完整历史声明](../examples/textdata/fonts/LICENSE.txt)和[内嵌许可](../examples/textdata/fonts/LICENSE.embedded.txt)。
4. `first`、`second` 和 `tag` 分别描述两种二维码和一个 Code 128 标签的生成。三个读取步骤引用前面产生的图片。`$步骤名.字段名` 是工作流内部引用，不是要提前准备的文件。

## 两个二维码引擎

[同一份参数](../examples/textdata/qr.json) 可以交给 `qr.segno` 和 `qr.qrcode`。它们分别使用 [Segno](https://segno.readthedocs.io/en/latest/api.html) 和 [python-qrcode](https://github.com/lincolnloop/python-qrcode) 编码。`compare qr` 在本机生成匿名评审页。模块会先验证可读性，再由评审者决定更喜欢哪一张。

| 参数 | 用法 |
| --- | --- |
| `text` | 必填。按照 UTF-8 字节写入，保留空白和换行。链接仅作为普通文字编码 |
| `error` | 默认 `M`。`L`、`M`、`Q`、`H` 的上限依次为 2953、2331、1663、1273 个 UTF-8 字节 |
| `scale` | 每个模块的像素边长，3 至 16，默认 10 |
| `border` | 四周各留 4 至 16 个模块，默认 4 |
| `dark`、`light` | 深色前景与浅色背景，格式为 `#RRGGBB`。默认黑白，要求灰度差至少 110 |

两者都使用常规 QR，把 UTF-8 数据写入一个字节模式的数据段，不写 ECI 标志，不自动提高纠错等级。相同输入会落在同一版号。每边像素数为 `(17 + 4 × version + 2 × border) × scale`，参见 DENSO WAVE 的[版号说明](https://www.qrcode.com/en/about/version.html)和[留白说明](https://www.qrcode.com/en/howto/code.html)。样例参数指定 Q 级纠错，版号和像素尺寸待实际生成后核对。两种引擎可能选用不同掩码，也可能给出相同图案。

返回 `image`、`width`、`height`、`version`、`error` 与 `verified`。生成器将 PNG 编码后重新打开，交给独立的 [ZXing-C++](https://pypi.org/project/zxing-cpp/) 识别。只有码制、原始字节和二维码纠错等级均符合预期时才保存。部分旧读码设备会自行猜测中文编码，正式印刷前还要用现场手机或读码器检查样张，避免缩放模糊和裁去留白。

## 一维条码与多码读取

`barcode.create` 输出黑白 PNG、`text` 完整内容和回读结果。`format` 取 `ean8`、`ean13` 或默认的 `code128`。`scale` 控制最窄条纹的像素宽度，范围为 2 至 6，默认 3。`label=false` 可隐藏下方文字。 启用文字标签时，`python-barcode` 使用其自身安装目录下的字体，不能用缺字示例的字体代替软件包。

- EAN-8 输入 7 位，EAN-13 输入 12 位，自动补校验位。也可以输入完整的 8 或 13 位号码，此时会验证末位并拒绝错误或多余的数字。请按字符串传入号码以保留前导零。
- Code 128 接受 1 至 64 个可打印 ASCII 字符。编码图案使用 [python-barcode](https://python-barcode.readthedocs.io/en/stable/supported-formats.html)，条纹按整数像素绘制，两侧各留 12 个最小模块。
- 示例牌号用于演示。正式商品应使用自己获分配的号码，并按实际印刷要求复核物理尺寸和识别质量。

`barcode.decode` 接受单帧 PNG、JPEG、WebP、BMP，最多 24 MiB、1600 万像素，最长边 12000 像素。识别 QR、EAN-8、EAN-13 和 Code 128。返回 `count`、`codes`、尺寸及 JSON 文件 `report`。无可读码时 `count=0`。每项保留 `format`、`text`、`encoding`、`bytes_base64`、`rotation` 和按 EXIF 校正后的四个角点。优先按 UTF-8 解码，失败时使用 ZXing 的文本解释。解码结果可能来自不可信来源，工具不会打开链接或执行内容。二维码本身和回读报告都能还原载荷，请按原文的敏感程度保管。

## Markdown 排版与网页转文字

`markdown.html` 接受 UTF-8 的 `.md`、`.markdown` 或 `.txt`，最多 256 KiB、10000 行、每行 8192 字符。解析过程中最多允许 50000 个块级标记，以控制稀疏表格补齐空单元格时的开销。示例提供[源文稿](../examples/textdata/article.md)，排版结果需另行生成。浏览器标题默认使用首个一级标题，可传 `title` 覆盖。有多个二级标题时默认生成页内目录，`toc=false` 可关闭。支持表格、代码块、删除线和打印样式。

按照 [markdown-it-py 的安全说明](https://markdown-it-py.readthedocs.io/en/latest/security.html)关闭原始 HTML，保留链接文字和图片替代文本，移除目标地址与图片嵌入。生成页只有内联 CSS 和页内目录，不加载外部资源或脚本。`images_omitted` 和 `links_removed` 记录移除的数量，输出上限 4 MiB。

`html.text` 使用 [Beautiful Soup](https://beautiful-soup-4.readthedocs.io/en/latest/) 静态读取本地 UTF-8 网页，支持 `.html`、`.htm`、`.xhtml`，最多 512 KiB。正文写入 `text` 指向的文本文件，另返回 `title` 和 `characters`。保留行内文字衔接、常规列表、表格制表符和预格式化缩进。跳过脚本、样式、嵌入对象、`hidden` 和简单的内联隐藏规则，不计算外部 CSS，也无法提取需要浏览器脚本加载的内容。

## 有界的 JSON 与 YAML 处理

`data.convert` 输入本地 UTF-8 的 `.json`、`.yaml` 或 `.yml`，`to=auto` 默认转为另一种格式。显式指定 `to=json` 或 `to=yaml` 可以直接重排同类文件，`sort_keys=true` 按键名排序。返回 `data` 文件、`format` 和 `nodes`。转换保留数据结构，原注释、空行以及引号样式会变化。

- 输入上限 1 MiB、50000 个节点、32 层，键名最长 1024 字符，对象的键也计入节点数。输出上限 4 MiB。拒绝重复键、多个 YAML 文档、显式标签、合并键、锚点、别名、非字符串键和非有限数值。
- 基于 [PyYAML SafeLoader](https://pyyaml.org/wiki/PyYAMLDocumentation) 只识别 JSON 风格的十进制数字、`true`、`false`、`null`、空值和 `~`。诸如 `0012`、`2026-12-03`、`on`、`yes` 的值保留为字符串。小数按浮点数读取，需要原样保留的小数或编号请用引号包裹。

`data.validate` 将 `src` 对照本地 `schema` 文件，示例见[备货数据](../examples/textdata/items.yaml)和[字段规则](../examples/textdata/items.schema.json)。规则限 UTF-8 的 `.json`、64 KiB、1536 个节点、16 层。使用 [jsonschema Draft 2020-12](https://python-jsonschema.readthedocs.io/en/stable/validate/) 的以下子集。规则不允许引用、外部模式地址、正则表达式或未知关键词。

| 用途 | 支持的关键词 |
| --- | --- |
| 类型和说明 | `type`、`title`、`description`、布尔规则 |
| 对象 | `properties`、`required`、`additionalProperties`、`minProperties`、`maxProperties` |
| 数组 | `items`、`prefixItems`、`minItems`、`maxItems` |
| 数字和字符串 | `minimum`、`maximum`、`exclusiveMinimum`、`exclusiveMaximum`、`minLength`、`maxLength` |
| 限定候选值 | 标量 `const`、最多 64 个标量的 `enum` |

`properties` 和 `prefixItems` 分别最多 128 项。校验结果在 `valid` 中。`errors` 记录数据位置 `path`、规则位置 `rule` 和关键词 `keyword`，位置使用 JSON Pointer，空字符串表示根节点。`max_errors` 默认 25，上限 100。`truncated=true` 表示还有更多错误。规则本身无效时操作报错，数据不合规时返回 `valid=false` 并保存 `report`，不会自动中止后续工作流。

## 名称比对、色板和缺字

**`text.match`** 接受 `queries` 列表，另提供 `choices` 数组或逐行排列的本地 `src` 名单。先执行 Unicode NFKC、大小写折叠和空白合并，再使用 [RapidFuzz](https://rapidfuzz.github.io/RapidFuzz/Usage/process.html) 逐项排序。默认 `ratio` 保留顺序，`token_sort` 适合以空白分隔的词序变化。默认最低分 `threshold=70`，每项最多展示 `limit=3` 个候选。`line` 从 1 开始，空行不参与匹配但保留原行号。`tied` 标明首位并列，即使 `limit=1` 也会检查第二名。结果只供复核，不自动合并记录。上限为 100 个查询、5000 个候选、每项 256 字符和 100000 对比较。

**`css.palette`** 用 [tinycss2](https://doc.courtbouillon.org/tinycss2/stable/api_reference.html) 静态解析本地 UTF-8 的 `.css` 文件，最多 256 KiB。统计常见颜色属性、渐变、阴影、变量声明和回退值中的十六进制、命名色、RGB、HSL、HWB 等字面量。合并相同的 8 位通道值，按出现次数排序并记录首次出现行号。不会解析远程导入、计算层叠或按像素面积取样。`image` 和 `colors` 默认显示前 32 色，`limit` 可设为 1 至 128。完整统计在 `report`。示例[样式表](../examples/textdata/theme.css)包含一个带透明度的颜色，色卡用棋盘底表示它。 色卡文字使用 Pillow 的默认字体。

**`font.coverage`** 用 [fontTools 的 Unicode cmap](https://fonttools.readthedocs.io/en/latest/ttLib/tables/_c_m_a_p.html) 检查本地单个 TTF 或 OTF，文件上限 32 MiB，`text` 最多 16384 个字符。仅检查常用格式 0、4、6、12、13 的首选子表，不安装字体。`checked` 和 `covered` 按不同码位计数，`missing` 按首次出现顺序列出字符、码位和次数。跳过空白、控制字符、格式控制符和变体选择符。组合字形、字体回退和最终渲染效果仍需在目标应用内检查。

