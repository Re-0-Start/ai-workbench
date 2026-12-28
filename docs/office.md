# 办公文档和数据报表

这 16 项操作在本机处理工作目录里的文件。输入文件保持原样，结果写入本次运行的新目录。无需启动 Office、WPS 或 PDF 阅读器，也不会把文档发到网络。

## 用一份订单生成三种报表

> 清理订单，把 N/A 记为空值，按订单号保留第一条。按门店汇总件数，用 Excel 保存完整结果，另做一份 Word 月报和三页 PPT，展示合计排名前三的门店。最后把三个文件读回来核对。

从工作台模块目录运行这两份示例。所有数据均为虚构。

~~~powershell
.\wb.cmd flow .\examples\office\monthly.json --workspace .\examples\office
.\wb.cmd flow .\examples\office\template.json --workspace .\examples\office
~~~

[月报流程](../examples/office/monthly.json) 读取 [示例订单](../examples/office/orders.csv)。删除 1 条空行和 1 条重复记录后，剩下 7 条明细，其中 6 条有数值，合计 58 件。Excel 保留 4 个门店和可编辑柱状图，Word 与 PPT 显示南站 27 件、东站 16 件、北站 8 件。流程最后三个步骤分别回读正文、幻灯片与工作表。运行结果中每步的 **result** 给出实际文件位置。

[周报流程](../examples/office/template.json) 建立一份有表格的 Word 模板，再填入 6 个字段。复用时保留模板，将第二步 **values** 换成下一周的数据即可。工作流中的 **$template.document** 指代第一步产生的文件。

## 操作速查

运行 **.\wb.cmd describe table.report** 可以查看参数、必填项和调用示例。把末尾的操作名换成表中的任一项即可。

| 操作 | 用途和主要参数 | 输出 |
|---|---|---|
| table.clean | 清理首尾空白和空行，用 null_tokens 标记缺失，numeric 转数字，dedupe_by 去重，select 选择列，rename 改名 | JSON、CSV 和删除行数 |
| table.profile | 检查完全重复行、各列缺失率、非空唯一值数和可解析数值个数 | JSON 和纯文本报告 |
| table.join | left、right 指定两表，keys 指定一列或多列，how 可选 left、inner、full | JSON、CSV 和两侧未匹配行数 |
| table.aggregate | value 指定数值列，group_by 使用列名数组，省略时全表汇总 | 有效数、缺失数、总计、均值、中位数和极值 |
| table.report | title 指定标题，group_by 使用一个列名，value 指定指标，top 取 1 至 6 | 完整分组 JSON、双工作表 XLSX、DOCX 和三页 PPTX |
| table.convert | format 选择 csv、tsv、json 或 xlsx | 转换后的单表文件及转义字段数 |
| excel.create | sheets 每项含 name、columns、records，可选 chart，支持柱状图和折线图 | 多工作表 XLSX，带筛选和冻结首行 |
| excel.extract | sheet 选择工作表，start_row 从 1 开始，max_rows 默认 1000 | 工作表清单、原始行数组 JSON 和截断标志 |
| word.create | title 和 sections，按节添加 heading、paragraphs、bullets、table 和分页 | A4 DOCX |
| word.extract | 从 DOCX 顺序读取正文、表格、分节页眉页脚 | 结构化 JSON、TXT 和短预览 |
| slides.create | title 和 slides，封面自动生成，每张内容页提供 bullets 或 table，可加 notes | 宽屏 PPTX |
| slides.extract | 逐页读取标题、普通文本、组合形状中的文字、表格和演讲备注 | 结构化 JSON、TXT 和短预览 |
| office.fill | 在 DOCX 或 PPTX 的同一段落内填充 {{字段}}，允许标签跨多个格式片段 | 新文档、替换次数、未用字段和缺失字段 |
| pdf.extract | 选择 pages，逐页读取可提取文本、未旋转纸张尺寸和旋转角 | JSON、TXT、短预览和无文本页码 |
| pdf.compose | 按 parts 顺序组合多个 PDF，每项有 src，可加 pages 和顺时针 rotate | 单个 PDF |
| pdf.split | pages_per_file 设置每份页数，默认每页一份 | 含顺序编号 PDF 的 ZIP |

## 数据处理约定

- 表格输入支持 CSV、TSV、XLSX 和 UTF-8 JSON。CSV/TSV 默认 UTF-8，可指定 gb18030 或带字节序标记的 utf-16。首行必须是非空、唯一的列名。JSON 可以是对象数组，也可以是带 columns 和 records 的对象。记录值允许字符串、有限数字、布尔值和 null。纯数据操作之间优先传递 **$上一步.data**，可保留前导零、缺失值和数字类型。
- 仅明确列入 numeric 的列才会在清理时转成数字。数值统计排除空值，遇到无法解析的非空值会报错。汇总列采用 count、missing、sum、mean、median、min、max，分组列须避免同名。没有有效数值的组总计为 0，均值与极值为空。月报按合计降序排列，同分按首次出现顺序，排名略去全部缺失的组。简报对过长组名和数值做缩写，完整分组在 JSON 与工作簿中。
- 关联默认要求右表非空键唯一。空键不匹配，文本编号 001 和数字 1 也不匹配。右表同名非键列追加 _right。需要多条匹配时显式指定 allow_many。清理去重默认区分大小写，按原始顺序保留第一条。
- Excel 按 [openpyxl 只读模式](https://openpyxl.readthedocs.io/en/stable/optimized.html) 读取所选表，默认取第一张可见工作表。日期和时间转成 ISO 文本。formulas 默认 literal，返回公式文本。cached 只能读取已有缓存，可能过期或为空。整个过程不会执行或重算公式。写入 XLSX 时文本始终作为字符串，超过 15 位的整数也作为文本保存。
- 导出 CSV/TSV 时字段统一加引号，可能被识别为公式的文本会加前导单引号，escaped 给出数量。某些表格程序重新保存 CSV 后会丢弃转义符。保留原始文本时建议使用 JSON，直接查看优先使用 XLSX。参见 [OWASP 的 CSV 公式注入说明](https://owasp.org/www-community/attacks/CSV_Injection)。

## 文档处理约定

按 [python-docx 文档对象](https://python-docx.readthedocs.io/en/latest/api/document.html) 的顺序遍历正文，表格只记录实际单元格，嵌套表格转成单元格内的文本。空段落、修订内容、浮动对象及图片文字可能不在结果中。PPT 的文字按形状存储顺序读取，演讲备注来自 [python-pptx 备注页](https://python-pptx.readthedocs.io/en/latest/user/notes.html)。不渲染版式，也不推断图像或图表里的数值。

模板只接受单行字符串，不执行表达式。标签名可含汉字、字母、数字、下划线、点和连字符。替换文本沿用标签起始位置的格式。默认 strict 为真，存在未赋值标签会停止。设为 false 可保留这些标签。支持 Word 正文、表格、页眉页脚、脚注尾注及 PPT 幻灯片、表格和备注，不处理母版或文档属性。替换后较长的文字可能重新换行。

PDF 页码从 1 开始。以下组合参数先加封面，再取正文第 4、3、2 页并顺时针转 90 度。

~~~json
{
  "parts": [
    {"src": "cover.pdf", "pages": "1"},
    {"src": "body.pdf", "pages": "4-2", "rotate": 90}
  ]
}
~~~

PDF 提取遵循 [pypdf 文本提取说明](https://pypdf.readthedocs.io/en/stable/user/extract-text.html)。扫描页、空白页和无法解码的字体都可能导致无文本，工具不会执行 OCR。分栏文档的文本顺序需核对。合并与拆分只复制页面，舍弃批注、链接、书签和交互字段，无法保留数字签名。不要使用这项操作进行敏感信息脱敏。

## 文件范围和验证

单个 Office、PDF 或 JSON 输入不超过 16 MiB，CSV/TSV 不超过 8 MiB。表格最多 10000 条记录、128 列、120000 个数据单元格，另有限制文本总量。每份 PDF 和合并结果最多 300 页。Office 包会检查路径、压缩比、总解压体积、XML 复杂度、宏和嵌入部件。包含嵌入工作簿的 PPT 图表、带活动对象或外部数据连接的 Office 文件以及加密、含附件或脚本的 PDF 会被拒绝。填充模板还需移除外部链接和不支持的域。保护性限制可能拒绝部分正常但复杂的文档。

提取结果可能含原文和备注。短预览仅遮蔽部分常见敏感标记，完整文件仍保留内容。请把输出目录按原文同等保管。

本地测试命令为 **python -X utf8 -m unittest tests.test_office -v**。测试用临时文件生成真实 DOCX、PPTX、XLSX 和 PDF，检查回读、公式文本、缺失值、重复键、选页、异常压缩包和两条示例流程。测试未使用桌面软件检查打印或投影效果。
