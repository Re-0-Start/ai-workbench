# 网页与桌面 WebView 前端检查

先用 `webqa.static` 读发布目录里的 HTML 和 CSS。确认页面及其脚本可信，并为当前工作区明确授权后，再用 `webqa.browser` 操作页面、截图并运行 axe-core。两项检查都只使用工作区内的静态文件。

## 用“今日阅读”试跑

把 [site 目录](../examples/webqa/site/) 复制到一个空工作区。可以这样交代 AI。

> 请检查 site 目录里的断链、图片和 HTML 标记。静态检查通过后，在已授权的示例工作区，用 390 × 844 的触摸视口和 1366 × 768 的桌面视口测试。点击“读完一页”，按回车再记一页，撤销一次。每步核对数字，最后应显示 1。请给出两个视口的截图、横向溢出和无障碍问题。

| 操作 | 可直接使用的输入 | 已保存的实测结果 |
| --- | --- | --- |
| `webqa.static` | [static.json](../examples/webqa/static.json) | [检查明细](../examples/webqa/evidence/static.json) |
| `webqa.browser` | [browser.json](../examples/webqa/browser.json) | [图文报告](../examples/webqa/evidence/browser.html) · [JSON 明细](../examples/webqa/evidence/browser.json) |

示例在新建的本地目录运行，使用 Chrome 150.0.7871.184、Playwright Core 1.66.0 和 axe-core 4.14.1。静态检查读取一个页面，核对三个本地引用。下表记录同一次浏览器测试的结果。

| 截图 | 操作与断言 | 横向溢出 | 本地请求 | axe 通过规则 | axe 违规规则 |
| --- | ---: | ---: | ---: | ---: | ---: |
| [移动视口 390 × 844](../examples/webqa/evidence/viewport-1-390x844.png) | 7/7 | 0 px | 4/4 | 26 | 0 |
| [桌面视口 1366 × 768](../examples/webqa/evidence/viewport-2-1366x768.png) | 7/7 | 0 px | 4/4 | 26 | 0 |

## 换成自己的页面

把编译完成的前端发布到独立的测试目录，例如 `dist`。只放已获授权、可以在页面上展示的文件和合成测试数据。可以把 WebView 宿主调用替换成项目自己的本地测试实现。工具不会启动宿主、执行构建命令、安装依赖或连接后端。

`webqa.static` 只需传入 `{"src":"dist"}`。它递归检查 UTF-8 的 HTML、HTM 和 CSS，识别常见的图片、样式表、脚本、表单、媒体、`srcset`、`url()` 和 `@import` 引用。它支持本地 `base`、根相对路径、目录下的 `index.html`、百分号编码及跨页锚点。检查项包含文件大小写、缺失文件、重复 ID、重复属性、页面标题、语言、图片替代文本和一级标题。外部链接仅计数，无网络请求。单页应用路由、动态 DOM、非常规 CSS 转义和完整 HTML 语法需要另行核实。

下面的 `webqa.browser` 示例在深色模式下打开一份本地搜索界面。相应元素和本地搜索逻辑需要由项目提供。

```json
{
  "src": "dist",
  "entry": "search/index.html",
  "color_scheme": "dark",
  "viewports": [
    {"width": 360, "height": 800, "mobile": true},
    {"width": 1280, "height": 800}
  ],
  "steps": [
    {"action": "fill", "selector": "#query", "value": "示例"},
    {"action": "press", "selector": "#query", "value": "Enter"},
    {"action": "visible", "selector": "#results"},
    {"action": "contains_text", "selector": "#results", "value": "示例文档"}
  ]
}
```

- `entry` 默认为 `index.html`，只接受站内的 HTML 文件名或用 `/` 分隔的相对路径。不能传网址、查询参数或脚本。
- 每次可测 1 至 4 个视口，宽 240–1920、高 240–1440。省略 `viewports` 时使用上表的两种尺寸。自定义视口的 `mobile` 默认为 `false`，设为 `true` 会模拟移动布局视口和触摸。像素比固定为 1。语言为简体中文，时区为 UTC，启用减少动态效果偏好。
- `color_scheme` 可选 `light` 或 `dark`。页面加载后以及操作结束后各等待 `settle_ms` 毫秒，默认 120，可调至 0–2000。等待异步数据时优先使用可见性或文本断言。
- 最多 10 个步骤。每步必须唯一定位可见元素，支持 `#id`、`.class`、标签名或 `[data-testid="save"]`。名称使用英文字母、数字、下划线和连字符。选择器最长 100 个字符。
- `visible` 检查可见性，`click` 触发点击，二者不带 `value`。`fill` 填入测试文本，拒绝密码和文件输入框。`contains_text` 在元素可见文本中查找区分大小写的字面子串。`press` 支持 Enter、Tab、Space、Escape 及四个 Arrow 方向键。`value` 最长 240 个字符。

每个视口拥有独立的浏览器上下文。首个失败步骤之后，剩余步骤标为 `skipped`。工具保留结束状态的可视区域 PNG，再对同一页面执行 axe 检查。要对比操作前后的界面，可先省略 `steps` 跑一次。浏览器不会捕获其他窗口或现有标签页。

## 怎么读报告

两项操作都返回 `summary` 指向的离线 HTML 和 `report` 指向的 JSON。浏览器还返回 `screenshots`。分享浏览器报告时，保留 HTML 和同目录、同名的 PNG。程序成功执行后，仍应检查 `passed` 的值。

| 记录 | 诊断方法 |
| --- | --- |
| `issues` | 从文件、行号、规则和目标路径定位静态问题。只展示前 500 条，计数覆盖全部。缺少一级标题计为提醒。 |
| `views[].steps` | 核对失败步骤和定位符。超时通常需要检查可见性、页面数据或预期文本。重复匹配的选择器需要缩小范围。 |
| `views[].layout` | 页面横向溢出超过 1 px 会报错。查看候选元素的左右边界和宽度，排查固定宽度、边距和长文本。移动布局宽于设备时还应核对 `meta viewport`。 |
| `views[].requests` | 查看缺失资源、被阻止的请求或策略违规。外部字体、远程接口和受限浏览器功能可能影响结果。 |
| `views[].axe` | 查看规则 ID、影响、规则说明、节点总数和最多八个定位示例。`needs_review` 列出需要人工判断的规则。 |
| `views[].timing` | DOMContentLoaded 和 load 结束时刻来自本次离线导航，单位为毫秒。仅作本地排查参考。 |

浏览器 `errors` 按视口和问题类别计数，覆盖步骤失败、溢出、移动视口异常、资源缺失或拦截、控制台错误、未捕获异常、axe 违规或未能检查等。`warnings` 统计 axe 待复核规则。只有错误为零时 `passed` 才为真。自动检查后仍需人工核对键盘焦点、读屏体验、视觉层级以及目标设备上的宿主集成。

## 执行边界

静态检查不运行项目代码。浏览器操作声明 `trusted_input`，由工作台检查工作区授权。请勿测试来历不明的页面。报告省略控制台原文、输入值和请求查询参数，图片仍可能呈现页面内容，定位符和文件名也会进入报告。请勿提供登录状态、账号、密钥或个人资料。

浏览器使用全新的无头 Chrome 和独立临时配置，开启 Chromium 沙箱及离线模式。Playwright 在进程内将虚拟站点请求映射到内存快照。程序不监听端口。仅向页面提供选定目录内的常见静态网页、CSS、JS/MJS、JSON、字体、图像和媒体。拦截外部请求、写操作和 WebSocket，禁用 Service Worker、嵌套页面、下载和设备权限。严格页面策略可能阻止 axe 注入，此时报告标记检查未完成。依赖原生桥接、联网、动态代码生成或后台工作线程的项目需另行实机测试。

目录最多 4096 项，跳过隐藏项、常见依赖及敏感文件、重解析点、符号链接和多重硬链接。静态检查每个文件最多 2 MiB，合计 16 MiB 和 20000 个引用。浏览器快照单文件最多 8 MiB，合计 32 MiB。每个视口最多响应 256 个请求和 48 MiB 数据，超过 12000 个 DOM 元素时跳过 axe 并报告错误。浏览器任务设有整体超时。超出限制时可选更小的发布目录或划分页面。

## 复核方法和依据

在工作台模块根目录运行 `python -X utf8 -m unittest tests.test_webqa -v`。测试会新建临时站点和输出目录。缺少本地浏览器、Node、Playwright Core 或 axe-core 时，浏览器测试明确标记跳过。故障用例覆盖断链、路径越界、缺少按钮名称、移动端缩放、隐藏文本误判、资源阻止和交互失败等情形。

请求接管、Service Worker 限制和 WebSocket 处理参考 [Playwright 网络文档](https://playwright.dev/docs/network) 与 [BrowserContext API](https://playwright.dev/docs/api/class-browsercontext#browser-context-route-web-socket)。沙箱和启动选项见 [BrowserType API](https://playwright.dev/docs/api/class-browsertype#browser-type-launch)。无障碍结果分类见 [axe-core API](https://github.com/dequelabs/axe-core/blob/develop/doc/API.md)，自动检查的覆盖边界见 [Playwright 无障碍测试指南](https://playwright.dev/docs/accessibility-testing)。
