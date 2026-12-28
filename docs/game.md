# 游戏开发与离线试玩

打开 [《潮灯航线》](../examples/game/tidelight.html) 即可试玩。网页内置地图、动画和音效合成代码，不需要联网、安装游戏引擎或启动服务。驾驶潜航器依次点亮三枚金色信标，最后抵达绿色圆环。教学关有 63 步，最短路线需要 46 步。

![教学关地图](../examples/game/preview.png)

使用方向键、WASD、屏幕按钮、点按相邻格或轻扫地图移动。`H` 提示下一步，`Z` 撤回，`R` 重来。音效默认关闭，可在右上角开启。系统启用减少动态效果时，地图改用静止绘制。每次进入新格消耗一步，碰墙不扣步数。可以先经过出口，集齐信标后仍须回到出口。恰好用完最后一步到达也算成功。

## 让 AI 串联工作流

> 用种子 807 生成 17×13 的地图，放四枚信标，给最短路径增加 30% 步数。用求解得到的路线重放，确认状态为 won，再制作一个蓝色潜航器，导出可离线玩的网页和可编辑的 Tiled 地图。我还要这组角色的透明图集和循环 GIF。

下表中的示例是参数对象。串联时将上一步返回的实际路径或路径数组作为后一步输入。相对路径按当前工作区解析。独立复现教学关时可将 [examples/game](../examples/game) 用作输入目录。

| 步骤 | 操作及示例 | 结果与核对方法 |
| --- | --- | --- |
| 1 | [`game.level_generate`](../examples/game/generate.json) | `level` 是带步数限制的 JSON，`text` 是纯地图，`preview` 是静态 PNG |
| 2 | `game.level_check`，把 `level` 设为第 1 步的同名输出 | 先检查 `connected` 和 `solvable`。再将 `solution` 传入同一操作的 `moves`，核对 `simulation.state` 为 `won` |
| 3 | [`game.sprite_create`](../examples/game/sprite.json) | 八张原创透明 PNG，`frames` 按动画顺序列出所有绝对路径 |
| 4 | `game.sprite_preview`，传入第 3 步的 `frames`，设 `fps=12`、`ping_pong=true` | `animation` 是 14 帧时序、1170 毫秒一轮的 GIF。`sheet` 和 `manifest` 保留原始帧和播放顺序 |
| 5 | `game.atlas_pack`，将第 3 步的 `frames` 传给 `sprites` | 返回 `atlas` 和 `manifest`，可直接交给 `game.atlas_unpack` 检查拆分结果 |
| 6 | [`game.export_web`](../examples/game/export.json)，传入第 1 步的 `level` 和第 3 步的 `frames` | `html` 是独立网页。只传 `{}` 会生成内置教学关。`hints=false` 可关闭提示 |
| 7 | `game.tilemap_export`，传入第 1 步的 `level` | 解压 `bundle` 后同目录保留 `course.tmj` 和 `reef.png`，从 Tiled 打开地图 |

### 关卡数据与验收

支持 UTF-8 文本逐行排布，或使用如下 JSON。`rows` 为必需项。`budget` 可设为 1 到 65535 的整数，省略时默认在最短路线基础上增加 35% 并向上取整。纯文本只保留格子布局，若要保留自定义步数，请使用 JSON。

```json
{
  "rows": ["#####", "#S.E#", "#.#.#", "#.*.#", "#####"],
  "budget": 8
}
```

`#` 是墙，`.` 是通路，`S` 和 `E` 各一个，`*` 最多八个。坐标从左上角的 `[0,0]` 起算，向右和向下为正。导入上限为 49 列、35 行。生成器最小为 7×7，`seed` 为 0 到 2147483647 的整数。`loops` 越高，越可能打通相邻通路。`slack=0` 要求按最短路线完成，`slack=1` 给双倍步数。

操作 `game.level_check` 只依赖 Python 标准库。它从起点和各信标广度优先搜索，再用动态规划比较所有收集顺序。计算时允许折返。`connected` 衡量从起点能否覆盖所有非墙格，`solvable` 只要求信标与出口可达、步数够用。这样可以保留与目标无关的装饰水域。`shortest_steps=-1` 代表目标不可达，`unreachable_targets` 给出坐标。若路径存在但超出预算，仍会给出最短路线。导出网页会拒绝不可解的关卡，Tiled 导出则允许保留待修正的地图。

`moves` 最多 65536 个英文字母，`U`、`R`、`D`、`L` 分别表示上、右、下、左，允许小写。胜负确定后忽略其余指令。完整记录保存在 `report` 指向的 JSON 中。用 [教学关](../examples/game/level.json) 和 [重放参数](../examples/game/replay.json) 复测，应得到 `won`、已收集 3 枚、剩余 17 步、碰墙 0 次。

### 精灵与图集

- 支持静态 PNG，输出统一为 8 位 RGBA。输入图片每边最多 4096 像素，每次最多读取 128 个文件，合计不超过 96 MiB 和 4096² 像素。输出不会保留原始附加元数据。网页角色可传 1 到 16 张同尺寸 PNG，每边最多 512 像素，按比例放进 64 像素方格，以每秒 8 帧播放。
- `game.sprite_slice` 按行从左到右切分规则网格。`width`、`height` 是单帧尺寸，`margin` 是四侧外边距，`spacing` 是相邻格的间隔。尾行有空白格时传 `count`。例如 16×11 的 PNG，帧为 4×4、外边距 1、间隔 1，可切出 3 列 2 行。
- `game.sprite_preview` 的 GIF 用 `background` 铺底，`scale` 只缩放 GIF。支持每秒 1 到 50 帧。把每个累计时间点舍入至 10 毫秒，再相减获得单帧时长。相邻相同画面可能在 GIF 里合并，`count` 和清单按原始播放时序计数。放大及往返播放后的像素总数也须在 4096² 内。序列帧保存参数参见 [Pillow GIF 文档](https://pillow.readthedocs.io/en/stable/handbook/image-file-formats.html#gif)。
- `game.atlas_pack` 要求文件名忽略大小写后仍唯一。默认每张图四周各留两像素，将边缘颜色扩展到边距中以减少采样接缝。`extrude=false` 将边距留空。尺寸默认取二的幂，`max_size` 默认 2048。布局搜索不旋转、不裁边，无法保证找到全部可行布局。必要时增加上限、减小边距或分批打包。`occupancy` 为原始精灵面积占整张图集的比例。
- `game.atlas_unpack` 从命名对象 `frames` 逐项读出 `frame.x`、`frame.y`、`frame.w` 和 `frame.h`。支持本工具的图集和动画清单。拆出的文件统一编号，`index` 记录原标签。所有路径由工作台分配，清单内的名字和 `meta.image` 不会作为磁盘位置使用。

### 瓦片与网页资源

`game.tilemap_export` 生成两层地图。`Terrain` 是图块层，`Markers` 是对象层，`spawn`、`beacon`、`exit` 分别落在对应格的中心。墙块带有布尔属性 `solid=true`。自定义 `tileset` 须为横排 17 格的透明或不透明 PNG。每格边长由 `tile_size` 指定，支持 16 到 64 像素。前 16 格的局部编号是相邻墙体的掩码，上方加 1，右方加 2，下方加 4，左方加 8。末格编号 16 表示通路，文件内全局编号统一再加 1。字段与编号参照 [Tiled JSON 地图格式](https://doc.mapeditor.org/en/stable/reference/json-map-format/)。

网页只嵌入本地生成的图像、固定脚本和 JSON 数据。标题按文本显示。脚本的 SHA-256 摘要写入页面的内容安全策略。若编辑运行逻辑，请修改 `resources/game/` 中的源文件并重新导出，确保摘要同步。摘要规则参见 [MDN script-src](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Content-Security-Policy/script-src)。

## 验证范围

从工作台模块根目录运行 `python -X utf8 -m unittest tests.test_game -v`。测试含像素往返、间距与边界、GIF 时序、独立广度优先求解器对照、最大关卡、胜负模拟和地图包结构。检测到本地 Node.js 时，还会核对网页规则与 Python 回放的一致性，并通过模拟 DOM 触发键盘、按钮和轻扫事件。没有 Node.js 时会明确跳过这两项。网页实际显示、触屏手感、音频输出和具体版本的 Tiled 编辑器导入需要另行实机核对。
