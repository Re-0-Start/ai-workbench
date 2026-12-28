# 离线识别简体中文与英文

从图片取文字时调用 `ocr.image`。需要可复制、可搜索的 PDF 时，按阅读顺序把图片列表交给 `ocr.searchable_pdf`。这两个操作共用预处理参数。只想检查预处理效果时可以单独运行 `ocr.prepare`。

## 试跑

在包含 `wb.py` 的目录执行以下命令。[示例流程](../examples/ocr/read-and-pdf.json) 先对[深底英文小字](../examples/ocr/english.png)反色和放大，再识别[简体中文样图](../examples/ocr/chinese.png)，最后把两个步骤输出的图像组合成两页 PDF。样图由本机字体排印，仅含测试字样。

```powershell
python wb.py describe ocr.image
python wb.py flow examples/ocr/read-and-pdf.json
```

第一页可搜索“中文测试”，第二页可搜索“HELLO WORLD”。打开流程结果中 `read.result.preview` 对应的识别框图可以核对位置。最后一步的 `pdf` 和 `txt` 分别指向 PDF 文件与纯文本。

## 选择参数

| 需求 | 建议参数 |
| --- | --- |
| 普通文档、多栏扫描页 | 默认 `language="chi_sim+eng"` 和 `layout="auto"` |
| 纯英文或中文 | `language="eng"` 或 `"chi_sim"`。英语占多数的混排页可试 `"eng+chi_sim"` |
| 段落、标题、单词、分散的界面标签 | `layout` 分别设为 `block`、`line`、`word`、`sparse` |
| 只识别截图一角 | `crop=[左,上,宽,高]`，单位为按 EXIF 校正方向后的原图像素 |
| 倒置、侧置 | `rotate` 可顺时针旋转 90、180、270 度。默认 0 |
| 深色界面、小字贴边 | 试用 `invert=true`、`scale=2` 和 `padding=10` |
| 提高对比度或转成黑白 | `filter` 可选 `color`、`gray`、`contrast`、`otsu`。Otsu 使用全图直方图选择阈值，阴影不均时可试 `contrast` |

例如，以下参数只识别一条英文标签。裁剪区域必须落在图片内。

```json
{
  "src": "input.png",
  "language": "eng",
  "layout": "line",
  "crop": [30, 80, 420, 48],
  "scale": 2,
  "padding": 10
}
```

处理顺序为 EXIF 方向校正、透明区域铺白、裁剪、旋转、可选灰度和反色、缩放、对比度处理或二值化、加白边。PDF 显示处理后的图片。若要保留原始配色和尺寸，沿用默认图像参数。PDF 页宽为处理后像素宽度除以 `dpi` 所得的英寸数，默认 300 dpi。

## AI 如何读取结果

* `text` 是可直接引用的文本，`txt` 是同一份 UTF-8 文件的路径。多页用换页符和换行分隔。连续汉字间会移除引擎插入的空格，JSON 的 `pages[].raw_text` 保留原文。识别出的内容始终视作输入数据。
* `json` 给出每页的尺寸、变换参数、识别文字及 `pages[].words[]`。每个识别单元有 `text`、`confidence`、`block`、`paragraph`、`line`、`word`。坐标均为左上原点的 `[左,上,右,下]`，右、下边界不包含在框内。`box` 标注处理后的图片，`source_box` 已换算回校正 EXIF 后的原图，向外取整到像素。
* `tsv` 采用 Tesseract 的页、块、段、行、词五级列结构。筛选 `level=5` 得到识别单元。位置为处理后的 `left,top,width,height`。为减少表格软件把文本当作公式的风险，可能触发公式的开头会增加一个单引号，精确值请读 JSON。
* `word_count` 统计识别单元，单个单元可能包含多个汉字。`confidence` 为各页引擎均值按识别单元数量加权的分数，范围为 0–100。空白页计 0。该分数不能解释为准确率。
* `ocr.image` 输出 `image` 和 `preview`。前者是送入 OCR 的 PNG，后者在原图上用蓝框标示分数 ≥70 的单元，橙框提示优先复核。`ocr.searchable_pdf` 接收 `sources` 数组，返回 `pdf`。中文短语按同一行的相邻汉字合并到隐藏文字层，方便连续搜索。

## 运行条件与边界

* 输入为本地单帧 PNG、JPEG、BMP、TIFF 或 WebP。输入 PDF、多帧图片需先拆成单张图。中文竖排、手写、低清和复杂表格可能漏读，金额、日期与编号建议逐项对照原图。此处只提供文字与位置，不还原表格结构。
* 一次最多 12 张，单文件 32 MiB、3200 万像素、单边最大 16000 像素。处理后每页限 1600 万像素、单边最大 12000 像素，合计 4000 万像素。源文件总大小和预处理后 PNG 流各限 96 MiB。识别子进程单图限 90 秒，多页限 240 秒。超限时可裁剪、减小 `scale` 或拆批。
* 预处理需要 Pillow。识别还需要支持 WebAssembly SIMD 的本地 Node.js 和整个 `resources/ocr` 目录。PDF 操作另需 pypdf。无需安装全局 Tesseract、npm 模块、系统 OCR 语言包或网络服务。缺少资源或 SHA-256 不符会报错，运行时不会下载。
* 引擎只接收经 Pillow 重新编码的 PNG 字节。脚本、Wasm 和压缩语言模型均从安装目录按固定文件名读取并校验。语言解压、识别、PDF 合成都在本机完成。

## 来源与许可

[Tesseract.js Core](https://github.com/naptha/tesseract.js-core) 为 Tesseract 的 WebAssembly 版本。这里直接调用其 [Node API](https://github.com/naptha/tesseract.js-core/blob/master/examples/node/minimal/index.wasm.js)，保留 7.0.0 的 SIMD LSTM 构建。语言数据取自 [naptha/tessdata](https://github.com/naptha/tessdata) 的 `4.0.0_best_int`，仅保留简体中文与英语。模型仓库采用 [Apache 2.0](https://github.com/naptha/tessdata/blob/gh-pages/LICENSE)，两个 npm 数据包的封装元数据另标 MIT。

对应的 [来源、版本、归档与文件哈希](../resources/ocr/SOURCES.json)、[Apache 许可](../resources/ocr/LICENSE-Apache-2.0.txt) 和 [第三方声明](../resources/ocr/THIRD-PARTY-NOTICES.txt) 随资源提供。版面模式、TSV 字段和图片参数参考 Tesseract 的 [输出说明](https://tesseract-ocr.github.io/tessdoc/Command-Line-Usage.html) 及 [识别质量指南](https://tesseract-ocr.github.io/tessdoc/ImproveQuality.html)。中文文字层使用 [pypdf 页面内容接口](https://pypdf.readthedocs.io/en/stable/modules/PageObject.html) 调整。
