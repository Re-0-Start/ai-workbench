# 原生界面测试

`nativeqa` 用自有应用的离线 XML 记录核对 Android、iOS 和 Windows 原生界面，还可为 Android 和 WPF 生成供开发者审查的测试源码。三个操作都不会连接设备、启动应用、搜索窗口、读取当前桌面或发送输入事件。结果中的 `executed: false` 表示没有执行应用。

## 先跑示例

从工作台模块根目录运行以下命令。所有示例均为合成数据。

```powershell
.\wb.cmd --pretty flow .\examples\nativeqa\recorded.flow.json --workspace .\examples\nativeqa
```

这条流程检查三种平台的触控尺寸和控件标签，再验证 Android 首屏有可激活的“打开设置”按钮，下一张快照中“接收通知”已勾选。最后用 [appqa.test_report](appqa.md) 导入回放产生的 JUnit。预期五步的 `result.verdict` 均为 `pass`，末步统计两条记录断言。把示例复制到临时测试目录，改动 `after.xml` 中的 `checked="true"` 为 `checked="false"` 后重跑，回放和汇总会给出 `fail`，失败用例名为 `snapshot_2_step_2_checked`。

命令成功只代表操作完成。自动化流程需另查每步的 `verdict`，防止把失败断言或待复核项计为通过。

## 检查单份界面树

`nativeqa.audit` 的必填项是 `platform` 和 `src`。建议对 Android 明确传入 `package`，限定待测构建的 applicationId。包含多个包时必填。iOS 和 Windows 应只导出自有应用的单个界面子树。

| 平台 | 导出格式与定位 | 触控参考值 |
|---|---|---|
| `android` | UI Automator 或 UiAutomator2 的 `hierarchy`，子节点使用 `class` 或完整控件类名。按 `resource-id` 的短名定位，如 `dev.example.demo:id/open` 写作 `open` | 通过 `scale` 传入 density，例如 320 dpi 通常取 2。参考 48 × 48 dp |
| `ios` | XCUITest 的 `AppiumAUT` 或 `XCUIElementType…` 节点，优先匹配 `identifier`，缺失时用 `name`。单独检查 `label` | 直接使用点。默认参考 44 × 44 pt，项目另有标准时调整 `min_target` |
| `windows` | UI Automation 或 WinAppDriver 风格的 XML，使用 `AutomationId`、`Name`、`IsEnabled`、`IsOffscreen`，控件类型来自标签名或 `ControlType` | 传入像素与 DIP 之比，例如 150% 缩放填 1.5，已用 DIP 导出填 1。采用 40 × 40 DIP 的项目参考值 |

尺寸支持 Android 的 `bounds="[左,上][右,下]"`、`width/height`、`Width/Height` 或 `BoundingRectangle="x,y,width,height"`。Android 和 Windows 缺少 `scale` 时会提示复核，避免把像素直接当逻辑单位。按需设置 `min_target` 覆盖每边的默认参考值。宽高任一不足就标记为 `small_target`。

输出 `report` 指向 JSON。检查项包含可用标签、缺少或重复的标识、边界和触控区域。Android 会考虑非交互子节点的文字，输入框中用户已经键入的文字不当作标签。iOS 的 `name` 可能来自本地化标签，请在应用中为测试目标配置稳定标识。Windows 的 AutomationId 允许在不同容器重复，此时单 ID 断言会报告歧义。只保留前 128 条 `findings`，总数见 `counts.findings`。`node` 从 1 开始，按原始 XML 元素的起始顺序计数，包含根节点。

`review` 表示出现需要人工判断的项目。记录只能估计可访问性。实际命中区域可能因扩展触摸区而不同，虚拟列表、语义合并、外部标签与自定义控件可能影响判断。请在专用测试环境中另行核对读屏、键盘导航、焦点顺序、遮挡和真实触控。

## 按顺序核对记录

`nativeqa.replay` 接收 `platform`、`snapshots`、`steps` 及可选的 Android `package`。以下样例在 [完整流程](../examples/nativeqa/recorded.flow.json) 中可直接使用。

```json
{
  "platform": "android",
  "package": "dev.example.demo",
  "snapshots": ["before.xml", "after.xml"],
  "steps": [
    {"id": "open", "action": "activate"},
    {"id": "notify", "action": "checked"}
  ]
}
```

- 每个 `id` 区分大小写，长度最多 96 个 ASCII 字符，首位为字母或下划线。后续允许字母、数字、下划线，Windows 和 iOS 还允许点和短横线。仅支持精确匹配。
- `present` 要求唯一匹配，`absent` 要求没有匹配。隐藏节点仍算存在。整份记录都缺少 ID 时无法证明控件缺失，`absent` 会失败。
- `visible` 检查可见标记，传统 Android 记录缺少标记时用有效可见边界推断。`enabled`、`disabled` 检查启用属性。`checked`、`unchecked` 检查 Android 可勾选控件、iOS 开关或 Windows Toggle 的状态。未知状态按断言失败处理。
- `activate` 核对记录中目标的唯一性、可见性、启用及交互条件，并将后续断言切换到下一份快照。对于缺少模式属性的部分标准控件会按角色估计可操作性。它不会发出点击，也无法证明前一操作导致了后一画面。
- 每次调用接收 1 至 64 步，最多 15 次 `activate`，最后一步必须是状态断言。快照总数等于 `activate` 次数加一。即使前置条件失败仍检查后续快照，让开发者一次看到所有不符项。Android 的包范围必须保持一致。
- 结果包含 `results`、`counts`、`report` 和 `junit`。通过 `$recorded.junit` 可传递到 `appqa.test_report`，其中 `recorded` 是流程中的步骤 ID。建议将静态断言与真实测试分成独立的 CI 测试套件。

## 生成待审查的原生测试

`nativeqa.harness` 使用同一套 `steps`。生成源码需要单次 `--trusted` 授权。工作台只向本次输出目录写入代码和报告，返回 `verdict: generated`，不会编译、安装或执行这些源文件。以下命令均针对示例。

```powershell
.\wb.cmd run nativeqa.harness --trusted --workspace .\examples\nativeqa --params .\examples\nativeqa\android-harness.json
.\wb.cmd run nativeqa.harness --trusted --workspace .\examples\nativeqa --params .\examples\nativeqa\windows-harness.json
```

### Android 原生 View

指定 `package` 和 `activity` 完整类名。审查生成的 `NativeQaTest.java`，仅在自有测试构建的 `src/androidTest/java/dev/aiwb/nativeqa/` 中使用。测试工程需配置 AndroidJUnitRunner、AndroidX Test Core、AndroidX JUnit 扩展和 JUnit 4。选择一台专用 Android 模拟器，使用隔离的模拟数据、调试包及 instrumentation 参数 `nativeqaDedicated=true`。测试要求目标 applicationId 精确匹配、调试标志开启，且 `Build.HARDWARE` 为 `ranchu` 或 `goldfish`。硬件名称仅作误操作防护，仍需确认运行目标。

测试在单个 Activity 的 View 层次中按本应用 ID 找到唯一控件，通过 `performClick()` 调用处理器。每步约 3 秒等待状态就绪，最多分派一次激活动作。仅适合单 Activity 的原生 View 场景，例如 Fragment 切换。跨 Activity、弹窗、Compose、WebView 或额外异步资源需要另写测试。该方式无法验证真实手势或触点位置。

### Windows WPF

指定 `root_id`，对应新建离屏控件的 `AutomationProperties.AutomationId`。将审查过的 `NativeQaFixture.cs` 加入专用 WPF 测试项目，使用带有运行中 Dispatcher 和 DispatcherSynchronizationContext 的 STA 测试线程。把已注入模拟依赖的控件传给 `await NativeQa.NativeQaFixture.RunAsync(root)`。根控件不能是 Window，不能具有父元素或已连接显示源。请对测试宿主设置独立超时。

以下小型夹具与 `windows-harness.json` 配套。代码放在上述测试线程的异步测试方法中，使用 `System.Windows.Controls` 和 `System.Windows.Automation`。

```csharp
var root = new StackPanel();
AutomationProperties.SetAutomationId(root, "TestRoot");
var open = new Button { Content = "打开设置" };
AutomationProperties.SetAutomationId(open, "OpenSettings");
open.Click += (sender, args) =>
{
    var notify = new CheckBox { Content = "接收通知", IsChecked = true };
    AutomationProperties.SetAutomationId(notify, "Notify");
    root.Children.Add(notify);
};
root.Children.Add(open);
await NativeQa.NativeQaFixture.RunAsync(root);
```

夹具对 800 × 600 DIP 的离屏树执行布局。可见断言检查布局尺寸和祖先的 Visibility。激活使用控件自身 UI Automation peer 提供的 Invoke 或 Toggle 模式。未覆盖真实屏幕可见性、窗口级路由、依赖 Loaded 的逻辑、其他 Windows UI 框架或跨进程交互。

两个模板都可能在测试宿主内触发应用自己的业务逻辑。使用前请审查事件处理器、依赖、清理逻辑和测试环境，隔离真实账号、文件、生产服务及设备。iOS 支持记录检查与回放，不生成可执行测试。

## 限制、复验与依据

XML 每份最多 4 MiB、12000 个元素、128 层、每节点 128 个属性。使用 `defusedxml` 并禁止 DTD、实体声明和外部引用。请提供去标识化的测试数据。报告不回显原始标签、输入值或控件 ID，生成的源码会包含明确传入的应用与控件标识。工作区文件名、源码和报告路径也应避开敏感内容。

从模块根目录执行 `python -X utf8 -m unittest tests.test_nativeqa -v`。在有 .NET Framework 4.x WPF 编译器和 Microsoft JDK 17 的 Windows 开发机上，设置 `NATIVEQA_COMPILE=1` 可附加 C# 库编译和 Java 语法解析。后者仅调用 [JavacTask.parse](https://docs.oracle.com/en/java/javase/17/docs/api/jdk.compiler/com/sun/source/util/JavacTask.html)，未链接 Android SDK。两项都不会运行生成的原生测试。

- Android 参考 [界面树导出实现](https://android.googlesource.com/platform/frameworks/testing/+/refs/heads/main/uiautomator/library/core-src/com/android/uiautomator/core/AccessibilityNodeInfoDumper.java)、[无障碍控件建议](https://developer.android.com/guide/topics/ui/accessibility/views/apps-views)、[ActivityScenario 生命周期](https://developer.android.com/reference/androidx/test/core/app/ActivityScenario)、[测试参数](https://developer.android.com/reference/androidx/test/platform/app/InstrumentationRegistry) 和 [View 点击语义](https://developer.android.com/reference/android/view/View#performClick())。
- iOS 参考 [XCUITest 导出属性](https://appium.github.io/appium-xcuitest-driver/latest/reference/element-attributes/) 和 [Apple 控件尺寸指南](https://developer.apple.com/design/human-interface-guidelines/accessibility)。Apple 区分默认值 44 pt 和最小值 28 pt。
- Windows 参考 [AutomationId 作用域](https://learn.microsoft.com/en-us/dotnet/framework/ui-automation/use-the-automationid-property)、[触控尺寸建议](https://learn.microsoft.com/en-us/windows/apps/develop/input/guidelines-for-targeting)、[WPF 自动化对等项](https://learn.microsoft.com/en-us/dotnet/api/system.windows.automation.peers.uielementautomationpeer.createpeerforelement)、[模式获取](https://learn.microsoft.com/en-us/dotnet/api/system.windows.automation.peers.automationpeer.getpattern) 和 [异步 Invoke 语义](https://learn.microsoft.com/en-us/dotnet/api/system.windows.automation.provider.iinvokeprovider.invoke)。
