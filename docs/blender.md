# Blender 三维建模与渲染

五项操作在本机运行。将 [Blender 样例目录](../examples/blender/) 设为工作区，下面的 JSON 文件即可作为相应操作的参数。使用工作台的 `flow` 命令运行 [三步流程](../examples/blender/flower-flow.json)，可一次生成花卉肖像、GLB、环绕动画、拼图和 OBJ。流程中的 `$bloom.model` 会取第一步生成的真实模型路径。

| 操作 | 可复现的输入 | 返回文件 |
| --- | --- | --- |
| `flower.blender` | [珊瑚色波斯菊](../examples/blender/cosmos.json) | `image` 为 PNG，`model` 为带顶点色的 GLB |
| `blender.scene` | [金属圆环、球体和底座](../examples/blender/scene.json) | `image` 为 PNG，`model` 为 GLB |
| `blender.render` | [透明背景示例](../examples/blender/render.json)，读取 [gem.obj](../examples/blender/gem.obj) | `image` 为 PNG |
| `blender.turntable` | [八个方位](../examples/blender/turntable.json)，读取同一网格 | `animation` 为循环 WebP，`sheet` 为 PNG 拼图 |
| `blender.convert` | [OBJ 转 GLB](../examples/blender/convert.json) | `model` 为指定的 `glb`、`obj` 或二进制 `stl`，输出格式须与输入不同 |

## 波斯菊

![单枝粉珊瑚色波斯菊、金黄花心与橄榄色叶片](../examples/blender/cosmos.png)

把 `{"size":768,"petals":8,"seed":42}` 交给 `flower.blender` 可复现上图的构图。三个参数都可省略，分别限定为 256 至 1600 像素、5 至 16 瓣和 0 至 100000 的整数。相同种子固定几何变化，渲染细节会受 Blender 版本和降噪器影响。

模型由曲面花瓣、207 朵螺旋排列的管状花、花萼、弯曲花茎及带叶脉的叶片组成。花瓣、叶片采用双面薄片，适合展示。GLB 保留网格、基础材质和顶点色。纸面、灯光、镜头以及花瓣透光和微细凹凸仅用于肖像渲染。用通用渲染器打开 GLB 时，光照、构图与示例图会有差别。该图是原创候选样张，尚未经过人工盲评。

## 创建场景和转台

![金属环与球体](../examples/blender/scene.png)

`blender.scene` 的 `objects` 接受 1 至 48 个对象。每个对象必填 `shape`，可选 `box`、`sphere`、`ico`、`torus`、`cylinder`、`cone`。默认中心在原点，尺寸约一个单位。可设置 XYZ 三元组 `position`、`scale`、`rotate`，旋转以度为单位，Z 轴向上。材质接受 sRGB 十六进制 `color`，例如 `#255254`，以及 0 至 1 的 `metallic` 和 0.05 至 1 的 `roughness`。

场景、模型渲染和转台都使用正交相机自动取景。`azimuth` 从 −Y 轴向 +X 轴旋转，默认为 32 度。`elevation` 控制相机高度角，默认为 22 度。`background` 可选 `ivory`、`white`、`slate` 或 `transparent`。静帧的 `size` 为 128 至 2048，默认 768。转台的 `size` 为 128 至 640，默认 320。转台按 `frames` 等分一周，支持 4 至 24 帧，默认 12 帧，`fps` 为 1 至 24，默认每秒 6 帧。所有方位使用同一放大倍率。

[查看示例动画](../examples/blender/gem.webp)

![切面晶体的八个观察角度](../examples/blender/gem-sheet.png)

## 文件与运行边界

- 单个输入和转换输出上限为 32 MiB。支持单场景、静态三角网格 GLB 2.0，最多 512 个节点和 512 个网格。纹理须为内嵌的静态 PNG 或 JPEG，总计最多 16,777,216 像素。外部 URI、稀疏访问器、压缩网格、动画、相机、蒙皮、形变和未列入支持范围的扩展会被拒绝。详见 [Khronos GLB 格式](https://registry.khronos.org/glTF/specs/2.0/glTF-2.0.html#glb-file-format-specification) 与 [Blender 顶点色导出说明](https://docs.blender.org/manual/en/5.3/addons/scene_gltf2.html)。
- OBJ 按 Y 轴向上读取，仅保留顶点与面，拒绝 `mtllib` 引用。最多 50 万顶点、300 万面角，每面 3 至 128 个顶点。STL 按 Z 轴向上读取，支持 ASCII 和二进制，最多 50 万个三角面。可把 `cad.panel` 的 `stl` 交给渲染或转台。转换时保持坐标数值，STL 无单位信息，跨软件使用前请确认比例。OBJ 和 STL 输出只提供几何，程序不检查水密性或制造适用性。
- 工作台通过 `ctx.tool("blender")` 定位 Blender。实测版本为 5.3.1，宿主 Python 需要 Pillow 及其 WebP 动画功能。调用采用后台、离线、出厂配置及禁止自动执行脚本选项，只运行内置脚本，不接收用户脚本和 `.blend`。Cycles 使用 CPU，渲染线程设为 2，单次子进程超时为 480 秒。选项含义见 [Blender 命令行手册](https://docs.blender.org/manual/en/5.3/advanced/command_line/arguments.html)。
- 在工作台安装目录运行 `python -X utf8 -m unittest tests.test_blender -v`。设定环境变量 `AIWB_BLENDER_EXE` 为本机 Blender 可执行文件的完整路径后，该命令也会运行真实渲染、格式往返、透明通道和动画帧数测试。
