# Godot 双向关卡与跨引擎精灵

用 [完整游戏工程](../examples/gamebridge/tidelight-godot.zip) 编辑《潮灯航线》，或用 [独立动画工程](../examples/gamebridge/hover-godot.zip) 查看精灵、图集和播放时序。两个 ZIP 都带有 `project.godot`。请分别解压到不同的空目录中，使用 Godot 4.4 的项目管理器导入，等 PNG 导入结束后按 F5。游戏工程含固定的 [GDScript 源文件](../resources/gamebridge/tidelight.gd)，独立动画工程不含脚本。生成、回读与解题都能在本地完成，无需安装编辑器。

![种子 807 的 17×13 关卡静态预览](../examples/gamebridge/preview.png)

用方向键、WASD 或点击相邻格移动。收齐四枚金色信标，进入绿色圆环。撞墙不消耗步数，经过尚未解锁的圆环后可以折返。最后一步抵达也算通关。Z 撤回一步并恢复相应信标，R 重来。

## 直接交给 AI 的工作流

> 用种子 807 生成一张 17×13 的可解迷宫，留 30% 的额外步数。让蓝色潜航器以每秒 12 帧往返播放。给我 Tiled 地图、Godot 工程和独立动画包。再从主场景回读地图，求最短路并重放，告诉我剩余步数。

在工作台模块根目录执行 [八步流程](../examples/gamebridge/flow.json) 的命令如下。

~~~powershell
.\wb.cmd flow .\examples\gamebridge\flow.json -w .
~~~

本例的地图有 76 步预算，回读后求得 58 步的最短路线。Python 重放结果为 `won`，收集四枚信标、剩余 18 步、碰墙零次。动画由八个不同画面组成，往返时序共 14 帧，单轮 1170 毫秒。静态图只展示地图。验证范围见文末。

| 调用 | 主要输入 | 可复用的输出 |
| --- | --- | --- |
| `game.export_godot` | `level` 接受 [游戏模块](game.md) 的关卡 JSON 或纯文本。空参数导出教学关 | `bundle` 是完整 ZIP，`project` 是项目入口，`scene` 是主场景，`tileset` 是可编辑的 TileSet，`tiles` 是配套 PNG |
| `game.godot_level` | `scene` 指向本模块生成并可在 Godot 中重绘的 main.tscn | `level` 可再次导出至 Godot、Tiled 或网页。`solution` 可传给 `game.level_check` 的 `moves` |
| `game.sprite_bridge` | 等尺寸 PNG 列表 `frames`，或一对 `sheet`、`manifest`。空参数使用原创潜航器 | `bundle` 是独立动画工程，还返回 `sprite_frames`、`sheet`、`manifest` 和 `unity` |

## 重绘地图再交回 AI

1. 打开 main.tscn，选择 Board 下的 Terrain 图层绘制地形，选择 Markers 图层绘制起点、信标与出口。地图从左上角坐标 (0,0) 开始，右侧与下方为正。Terrain 须铺满一个不超过 49 列、35 行的矩形。运行时使用格子判断通行，无需物理碰撞体。
2. 两层共用 tiles.tres。图集只有一行，单格 32 像素。第 0 至 15 列为墙体，按上、右、下、左相邻墙分别加 1、2、4、8。第 16 列为水面通路。Markers 只能在通路上绘制，第 17 列为起点，第 18 列为信标，第 19 列为出口。起点与出口各一个，信标最多八个。运行时潜航器会替换起点图块。
3. 选中根节点 Tidelight，在检查器中修改 Move Budget，允许 1 到 65535 步。保存场景后将 main.tscn 交给 `game.godot_level`。该工具仅读取两层格子、步数与可选的来源种子，不会执行场景或打开场景引用的任何路径。
4. 检查 `solvable`。`shortest_steps=-1` 表示存在不可达目标，正数超过预算时可以调高步数。重新导出会按当前地形更新墙体邻接样式和窗口大小。原始种子只说明来源，手工改动由回读得到的 `level.json` 保存。

回读只处理本模块的场景结构。请保留根节点和两个图层的名称、父路径，保持图块来源 ID 为 0，无旋转、翻转或替代图块。文件上限 512 KiB。支持格式 3 的文本场景中单行的 Base64 或十进制 PackedByteArray，二进制图层版本为 0。请保留主工程作为美术和脚本的原件。回读只还原关卡数据，编辑过的自定义节点、视效、脚本及资源不会进入关卡 JSON。

自制地形可将 `game.tilemap_export` 的 `tileset` PNG 交给游戏工程导出的同名输入。使用 544×32 的横排 17 格图，程序会附加三个标记。导出结果中的 `tileset` 已是 Godot 资源文件，重新使用原图时请保留传入的 17 格 PNG。

## 动画与图集

两种工程都接受同一组美术输入。逐帧提交时可提供 1 到 128 张同尺寸 PNG。也可使用 `game.sprite_preview` 的 `sheet` 与 `manifest`，或将 `game.atlas_pack` 的 `atlas` 传给 `sheet` 并附上清单。图集支持不等尺寸、未旋转、未裁边的矩形。PNG 每边至多 4096 像素，读取总量至多 96 MiB，原图和所有帧各自合计至多 4096² 像素。清单上限 512 KiB。文件名统一编号，原始 PNG 附加信息不随输出传递。

没有时序时按 `fps` 生成，允许每秒 1 至 60 帧，默认 8。带 `animation` 时，清单决定实际播放次序与时长，可重复引用，最多 256 个事件，每项为 10 到 60000 毫秒。`count` 统计播放事件，`duration_ms` 为一轮的总时长。独立精灵工程可以设置 `clip` 和 `loop`。

| 目标 | 交付文件 | 使用方法 |
| --- | --- | --- |
| Godot | sprite_frames.tres、atlas.png | 在 AnimatedSprite2D 中编辑 SpriteFrames。每个不同矩形使用一个 AtlasTexture。帧时长倍率等于毫秒数乘以动画速度再除以 1000 |
| PixiJS | atlas.json、atlas.png | 使用 Spritesheet 的 `animations[clip]` 获取帧序列。需要可变时长时，再按额外的 `animation` 数组读取 `duration_ms` |
| Unity | unity.json、atlas.png | 清单采用工作台自定义的 `aiwb.unity.sprite-create.v1` 结构。对每项使用 `Sprite.Create(texture, rect, pivot, pixelsPerUnit)`。这是 API 参数数据，Unity 不会把此 JSON 自动识别为切图配置 |

Unity 中按原像素尺寸导入 PNG，避免自动缩放。清单中的 `rect` 从纹理左下角计算，纵坐标为图集总高减去原左上角纵坐标再减去帧高。`pivot` 为归一化中心点 (0.5, 0.5)，`pixels_per_unit` 默认 32。`animation` 中的 `frame` 对应 `sprites` 中的 `name`。工作台不会创建 Unity 项目、修改 .meta 文件或运行用户脚本。

## 格式依据和已验证范围

场景、图层和资源分别参照 [Godot TSCN 文本格式](https://docs.godotengine.org/en/4.5/engine_details/file_formats/tscn.html)、[TileMapLayer API](https://docs.godotengine.org/en/4.4/classes/class_tilemaplayer.html) 与 [Godot 4.4 图层的读写实现](https://github.com/godotengine/godot/blob/4.4-stable/scene/2d/tile_map_layer.cpp#L2584-L2637)。图块数据含一个 16 位小端版本号，接着每格 12 字节，按地图坐标、来源 ID、图集坐标和替代编号排列。

动画参照 [Godot SpriteFrames](https://docs.godotengine.org/en/stable/classes/class_spriteframes.html)、[AtlasTexture](https://docs.godotengine.org/en/stable/classes/class_atlastexture.html)、[PixiJS Spritesheet](https://pixijs.download/release/docs/assets.Spritesheet.html) 和 [Unity Sprite.Create](https://docs.unity3d.com/6000.0/Documentation/ScriptReference/Sprite.Create.html)。

在模块根目录运行 `python -X utf8 -m unittest tests.test_gamebridge -v`。测试包含真实工作流、随附工程对照、按字节核对小地图、49×35 上限、跨引擎像素往返、往返动画时序、错误输入与损坏场景。工程生成和回读均不启动游戏引擎。

固定脚本另外使用 [gdtoolkit 4.8.0](https://pypi.org/project/gdtoolkit/4.8.0/) 的语法规则与 [Lark 1.2.2](https://pypi.org/project/lark/1.2.2/) 做过一次离线语法解析。为使用标准正则引擎，只将标识符规则限定为本脚本使用的 ASCII 字符。脚本通过，故意破坏的函数声明被拒绝。[校验记录](../resources/gamebridge/parser-check.json) 包含下载地址、许可证、包和脚本摘要。解析包没有安装或随工作台分发。尚未在 Godot 中验证类型检查、实际导入、播放与交互，也没有启动 PixiJS 或 Unity。
