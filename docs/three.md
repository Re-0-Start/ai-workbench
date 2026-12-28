# 离线三维展台与游戏精灵

直接打开 [潮声收音机展台](../examples/three/viewer.html)，或查看 [桌面截图](../examples/three/preview.png)、[窄屏截图](../examples/three/mobile.png)、[透明精灵表](../examples/three/sheet.png) 和 [循环 WebP](../examples/three/turntable.webp)。收音机由 47 个原创轮廓零件构成，共 8,616 个三角面。展台和精灵帧都通过相机围绕实际网格渲染。

## 重建样例

在工作台中将 [radio.flow.json](../examples/three/radio.flow.json) 交给 `flow`。该文件包含全部建模参数，逐步生成模型、校验报告、展台、图集，并调用 `game.atlas_unpack` 验证图集可供游戏工具读取。没有外部输入和联网步骤。单独调用各操作时，可将工作目录设为 `examples/three`，并使用下表的参数文件。

| 操作 | 输入 | 主要产物 | 运行条件 |
| --- | --- | --- | --- |
| `three.extrude` | [radio.json](../examples/three/radio.json) | [model.glb](../examples/three/model.glb) | Node.js、内置 Earcut |
| `three.inspect` | `{"src":"model.glb"}` | 模型摘要、世界坐标包围盒、SHA-256 和 JSON 报告 | Python 标准库 |
| `three.viewer` | [viewer.json](../examples/three/viewer.json) | 单文件 HTML，内含压缩的 Three.js、Tween.js 和许可证 | 生成使用内置 JS 文件，查看需要支持 WebGL 2、DecompressionStream 和 ES 模块的新版浏览器 |
| `three.sprites` | [sprites.json](../examples/three/sprites.json) | 透明 PNG 序列、图集、[帧矩形和时序](../examples/three/sheet.json)、循环 WebP | Node.js、Chrome 或 Edge、内置 Three.js、Playwright Core 和 Pillow |

## 从一个零件开始

```json
{
  "parts": [
    {
      "points": [[-1,-1],[1,-1],[1,1],[-1,1]],
      "holes": [[[0,-0.6],[0.6,0],[0,0.6],[-0.6,0]]],
      "depth": 0.35,
      "bevel": 0.06,
      "position": [0,0,0],
      "rotation": [0,0,0],
      "color": "#078E83",
      "metallic": 0.25,
      "roughness": 0.35
    }
  ]
}
```

- 右手坐标，+Y 向上，单位为米。在局部 XY 平面绘制 `points`，沿 +Z 从 0 挤出至 `depth`。先应用局部 XYZ 欧拉角（度），再按 `position` 平移。每件独立生成网格，重叠部分保留，不执行布尔合并。
- 每件最多 512 个点（包括最多 16 个通孔），总计最多 48 件、4,096 个点。允许反向输入和重复首点闭合。请移除连续共线点、折返边、自交、相切、交叠与嵌套孔。坐标会转换为 float32。
- `bevel` 是两端 45° 直倒角的宽度，必须小于深度的一半。尖角和狭窄区域可能令偏移轮廓相交，遇到拒绝时可减小倒角。程序按面积和边配对检查端面，并尝试拆分对齐孔边上的多余长边。每个端面使用 XY 归一化 UV，侧壁沿各环周长和深度展开。折面法线、UV 接缝采用分离顶点。侧壁和端面共享 UV 范围，贴图时可能需要再次展开。
- `color` 为 sRGB 十六进制，写入 GLB 前转为线性颜色。金属度和粗糙度取值 0 到 1。

## 展台与转台

拖动或使用方向键旋转。滚轮、双指或加减键缩放。双击复位。数字键 1 至 4 切换初始、正面、右侧和顶部，空格控制转台，W 切换线框。快照按钮下载不含工具栏的 PNG。支持 `porcelain` 和 `ink` 两种主题。开启系统减弱动态效果时，展台跳过自动播放和镜头过渡。

`azimuth` 从 +Z 向 +X 增大，`elevation` 是相机仰角。展台使用透视镜头。精灵使用固定正交镜头，背景透明，不渲染地面。相机等间距转满一周，不重复首帧。支持 2 至 32 帧，单帧 64 至 512 像素，图集边长最多 4,096 像素。三角面数乘以帧数不能超过 320 万。帧序列和图集保留每个角度，WebP 编码器可能合并相同画面。不同显卡及浏览器版本的抗锯齿和反射细节可能略有差异。

## GLB 支持范围与数据边界

`three.inspect` 检查本工具支持的静态子集，覆盖文件块长度、对齐、访问器范围、节点关系、变换、位置极值、法线长度和三角形索引。统计按场景中实际实例累计，坐标范围包含所引用位置访问器中的所有顶点。报告不代表整个 glTF 规范合规、几何无自交或适合制造。

- 接受 GLB 2.0 单场景、单内嵌二进制块、三角网格、可选无符号整数索引和不透明纯色 PBR 材质。支持 float32 的 POSITION、NORMAL、TEXCOORD_0、TANGENT。展台使用位置、法线、索引和纯色材质。支持 TRS 和无剪切矩阵。
- 排除 URI、外部文件、扩展、纹理、压缩网格、动画、骨骼、变形目标和稀疏访问器。文件最多 16 MiB，JSON 块最多 2 MiB，最多 256 个网格、512 个节点和 512 个实例化图元，实例化后顶点和三角形分别最多 20 万。
- 只将验证过的数值、必要几何数据和展台参数写入预览包。浏览器通过 `textContent` 显示标题。HTML 使用脚本与样式哈希，禁止网络连接。精灵渲染仅在离线临时浏览器上下文中运行固定展台，未提供打开用户网页、加载脚本或访问网络的输入。

实现参考 [Khronos glTF 2.0 规范](https://registry.khronos.org/glTF/specs/2.0/glTF-2.0.html) 的数据布局和坐标约定、[Earcut 文档](https://github.com/mapbox/earcut) 的孔洞索引与三角剖分限制、[Three.js WebGLRenderer](https://threejs.org/docs/pages/WebGLRenderer.html) 的渲染接口以及 [Tween.js 指南](https://tweenjs.github.io/tween.js/docs/user_guide.html) 的缓动控制。依赖按工作台锁定版本使用，原授权文件保留在各自 npm 包内。
