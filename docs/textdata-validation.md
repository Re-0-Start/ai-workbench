# textdata 验证状态

**动态验证 0/11。** 11 项操作均未运行，[18 个测试方法](../tests/test_textdata.py)也全部未运行。未确认项目能否独立运行。仓库中的文件和示例仅供审阅。

- 已静态核对[示例输入](textdata.md)、文件引用、操作名、参数字段、步骤间引用及依赖登记。没有执行工作流，也没有生成、解码或展示示例图。
- [缺字检查样本](../examples/textdata/fonts/DejaVuSansMono.ttf) 与 python-barcode 0.16.1 标签中的字体具有相同的 Git blob 标识。随附 [DejaVu 2.30 许可](../examples/textdata/fonts/LICENSE.txt)和[字体内嵌通知](../examples/textdata/fonts/LICENSE.embedded.txt)。没有安装字体。字体身份核对不能证明字形渲染或覆盖结果。
- 13 个直接依赖及 8 个间接依赖的软件包均未随附。条码标签仍使用另备的 python-barcode 包内字体，CSS 色板使用 Pillow 默认字体。详见[依赖、获取与许可](textdata-dependencies.md)。

尚待验证的操作包括 `barcode.create`、`barcode.decode`、`css.palette`、`data.convert`、`data.validate`、`font.coverage`、`html.text`、`markdown.html`、`qr.qrcode`、`qr.segno` 和 `text.match`。
