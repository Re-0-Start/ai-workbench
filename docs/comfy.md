# ComfyUI 工作流编排

用四个离线操作准备文生图、图生图和分镜试稿。**工作台仅生成与检查 JSON**。所有操作都返回 `rendered: false`，不会启动 ComfyUI、读取模型或参考图、下载资源、提交任务或调用模型 API。

实际出图另需可信的 ComfyUI、获准使用且自带 MODEL、CLIP 和 VAE 的兼容检查点。示例采用 SD 1.5 工作流的文件名，没有附带权重。图生图还需准备有权使用的单帧参考图。请先核对来源、许可、文件名、输入尺寸和可用显存。

## 先试一遍

从含 `wb.py` 的目录执行。示例只用 Python 标准库。

```powershell
python wb.py run comfy.build --params examples/comfy/txt2img.json
python wb.py run comfy.build --params examples/comfy/img2img.json
python wb.py run comfy.validate --params examples/comfy/validate.json
python wb.py run comfy.compare --params examples/comfy/compare.json
python wb.py run comfy.variants --params examples/comfy/storyboard.json
python wb.py flow examples/comfy/compare.flow.json
```

| 操作 | 主要结果 | 适合做什么 |
| --- | --- | --- |
| `comfy.build` | `graph`、`summary`、`sha256` | 把短参数表编成独立的 API 工作流文件 |
| `comfy.validate` | `valid`、`issue`、`summary`、`sha256` | 离线检查支持的两类图。以 `result.valid` 判断图是否通过 |
| `comfy.compare` | `equal`、`differences`、两份文件的 SHA-256 | 核对两个工作流的生成参数。按连线定位，忽略节点编号、标题及输出前缀 |
| `comfy.variants` | `graphs`、`manifest`、`count`、`review` | 同一种子配对比较多个参数，或把多条分镜提示排成清单 |

打开[文生图参数](../examples/comfy/txt2img.json)与[对应 API 图](../examples/comfy/txt2img.api.json)，可以看到 `positive` 和 `negative` 分别进入两个 CLIP 编码节点。文生图从空潜空间开始。设置 `reference` 后，[图生图参数](../examples/comfy/img2img.json)会得到[带参考图的 API 图](../examples/comfy/img2img.api.json)。新图使用 Lanczos 缩放并居中裁到目标比例，再用 VAE 编码。重要细节靠近边缘时，先调整参考图的构图。

输出的 `prompt.json` 对应 ComfyUI 的 **File → Export (API)** 节点映射。每条连线由源节点 ID 字符串和从零开始的输出口序号组成。交给独立、已授权的客户端时，这个对象是请求体中 `prompt` 的值。普通画布布局文件和带有 `prompt` 外层的整个请求体不在检查范围内。工作台不会发送请求。可对照[官方 API JSON 示例](https://github.com/Comfy-Org/ComfyUI/blob/master/script_examples/basic_api_example.py)与[官方服务端路由说明](https://docs.comfy.org/development/comfyui-server/comms_routes)。

## 设计一组可复核的对照

[五步示例](../examples/comfy/compare.flow.json)先写图、校验，再为种子 731 和 732 分别安排两种步数与两种 CFG，得到八份图。最后两步将 `$series.review` 作为 `prompt.compose` 的参考资料，写出审阅任务与量表，用 `prompt.check` 检查文本结构。[提示词包说明](prompt.md)介绍了生成文本的使用方式。整份审阅任务面向读者或助手，不应直接粘进 CLIP 的画面描述。

1. 在 `grid` 提供候选值。支持 `positive`、`seed`、`steps`、`cfg`、`sampler_name`、`scheduler`、`denoise`。按此顺序交叉组合，最右侧的轴变化最快。每轴去掉重复值后再提交，总数须为 2–32。
2. `seed_count` 从原种子开始连续取值，默认 1。指定离散种子时使用 `grid.seed` 并省略 `seed_count`。固定同一种子、模型和构图，每次比较只改变一个参数。跨设备、引擎版本和模型文件的输出可能不同。
3. 用 `manifest.json` 对照每个 `AIWB_001` 等前缀，查看 `changes`、采样设置和文件 SHA-256。清单使用相对文件名。摘要按文件字节计算，所以排版不同也会改变摘要。比较参数请用 `comfy.compare`。它不会判断两张图的像素或质量，也无法核实同名模型文件是否相同。
4. [分镜示例](../examples/comfy/storyboard.json)用三条天文台晨昏提示配两种降噪强度，产生六份图。清单的 `positive_index` 从 1 开始，`review.axes.positive` 仅给出序号。各幅独立，可供后续挑选关键帧。时间连续性、运动和动画合成需要另外处理。

## 本包的检查范围

以下边界仅适用于此轻量实现。模型和引擎本身可以有不同要求。通过检查表示符合这套静态规则，无法证明外部文件可信、模型可用或实际执行一定成功。

| 项目 | 限制 |
| --- | --- |
| 图文件 | `src`、`before`、`after` 均由工作区解析。UTF-8 的 .json，最大 128 KiB，拒绝重复键和非有限数值 |
| 图结构 | 7 个文生图节点或 8–9 个图生图节点。仅数字 ID，1–9 位。只接受 `class_type`、`inputs` 和可选的 `_meta.title`。所有节点必须通向唯一的 `SaveImage` |
| 支持的节点 | `CheckpointLoaderSimple`、两个 `CLIPTextEncode`、`KSampler`、`VAEDecode`、`SaveImage`。文生图另用 `EmptyLatentImage`，图生图另用 `LoadImage`、可选 `ImageScale` 和 `VAEEncode` |
| 资源引用 | `checkpoint` 仅允许 .safetensors 文件名，`reference` 仅允许 PNG、JPEG 或 WebP 文件名。使用普通英文、数字、常用汉字、短横线、下划线、点与内部空格，不接受目录、路径、URL、输出目录标记或动态文件名 |
| 画面 | 宽高默认 512，各为 64–2048 的 8 倍数。空潜空间批次固定 1。导入无缩放的图生图流程时，摘要的宽高显示 `input`，实际大小取决于参考图 |
| 提示词 | `positive` 必填且非空白，`negative` 默认空。各最多 2048 字符，拒绝明显凭据和额外嵌入、LoRA 引用 |
| 采样 | 种子 0–9007199254740991，步数 1–100，CFG 0–30。文生图 `denoise` 固定 1，图生图范围为 0.1 至小于 1，默认 0.55，较小值通常更保留参考图 |
| 算法 | `euler`、`euler_ancestral`、`heun`、`dpmpp_2m`，可配 `normal`、`karras`、`simple`、`exponential`。默认采用 `euler` 和 `normal` |

**诊断与隐私**　`comfy.validate` 遇到内容不合规会返回 `valid: false`，`issue` 提供首个错误的代码和可定位的节点及输入名。路径或文件类型错误会让操作失败。先排查 `missing_node`、`port_index`、`port_type` 和 `cycle` 指出的连线，再检查 `profile`、`input_fields` 和 `invalid_value` 所指的结构及取值。比较和批量编排会重新校验输入，拒绝不支持的图。

提示词与资产名称保存在本地 API 图内，日后引擎也可能把它们写入图片元数据。清单与审阅摘要省略这些字段的原文，比较结果只标记它们是否变化。敏感内容筛查存在遗漏，分享前请人工检查，勿输入凭据。

工作流依据[官方文生图教程](https://docs.comfy.org/tutorials/basic/text-to-image)和[官方图生图教程](https://docs.comfy.org/tutorials/basic/image-to-image)设计。节点端口和枚举值参照[内置节点定义](https://github.com/Comfy-Org/ComfyUI/blob/master/nodes.py)与[采样器和调度器定义](https://github.com/Comfy-Org/ComfyUI/blob/master/comfy/samplers.py)。天文台设定、提示文本和参数对照为本包原创示例。
