# Android 原生回归测试包

**`androidlab.prepare` 负责构建、验签并生成测试工程。** 返回 `verdict=prepared` 和 `executed=false`。Windows 上没有启动 ADB、模拟器或 Appium，也没有访问真机。只有在独立环境运行生成的脚本后，才能根据 UI 断言和截图评估实际表现。

## 试用内置计数器

在工作台目录运行以下流程。需要本机完整 JDK、Android API 36 平台及包含 AAPT2、D8、zipalign 和 apksigner 的 Android Build Tools。所有构建均在本地完成，无需 Gradle、网络下载或额外签名材料。

```powershell
.\wb.cmd flow examples/androidlab/fixture.flow.json --trusted
```

第一步从随包 Java 与 XML 源码构建 `dev.aiwb.counter`，并在 JVM 运行 4 项计数器逻辑检查。每次使用独立的临时测试证书，生成的 APK 摘要会随签名变化。工作台只导出已签名的 APK，临时签名材料随构建目录清除。第二步由 `appqa.apk` 独立核验包名、签名、SHA-256、权限和目标系统兼容性。

默认用例核对初始值 0，点击加一并核对 1，再点击重置并核对 0。下面的七步用例还检查第二次加一。

```powershell
.\wb.cmd run androidlab.prepare --params examples/androidlab/increment.json --trusted
```

## 测试获准的自有 APK

同时提供工作区内的 `src`、可信构建记录中的 `expected_id` 和 `expected_sha256`，以及 `steps`。仅接受不超过 32 MiB、无请求权限、单一签名证书、单一同包启动 Activity 的独立 APK。拒绝系统包、分包、共享 UID 和测试插桩。使用专门的合成测试构建，保留正式应用现有权限与配置。

| 字段 | 用法 |
| --- | --- |
| `id` | 资源短名，例如 `count`。执行器加上已核验的包名前缀 |
| `action` | `visible`、`enabled`、`disabled`、`checked`、`unchecked`、`text`、`activate` |
| `value` | 仅 `text` 必填，最多 96 个可显示字符，逐字匹配 |

用例限 1 至 16 步，每次 `activate` 后须紧跟一次状态断言。禁止传入设备序列号、ADB 端口、AVD 路径、坐标、脚本或命令。运行程序只对目标包内唯一、可见、启用、可点击且屏幕范围内的节点发出点击。未匹配时重试，失败后跳过剩余步骤。计划文件保留预期文字，截图也可能包含显示内容，测试仅使用合成数据。

## 读取产物

| 产物 | 用途 |
| --- | --- |
| `preparation.json` | 记录本机构建、签名、Android SDK 文件状态及尚未执行的原因 |
| `androidlab.zip` | 包含以下五个文件，可转交专门的隔离测试环境 |
| `subject.apk` 与 `plan.json` | 已核验的测试应用、摘要、启动入口和断言序列 |
| `run_lab.py` | 基于标准 Android SDK 和 UI Automator 的 Linux 执行器 |
| `appium_cases.py` | 适用于专用 CI 夹具的可选 Appium Python 用例，不自动启动或连接 Appium |
| `README.md` | 独立运行条件、操作及退出码说明 |

生成包的两个 Python 文件都核对用例计划摘要。标准执行器还会复制 APK 并二次核对摘要。只使用受信来源的整包，摘要比对无法确认脚本本身的来源。

### 执行与证据

仅在已有的独立 Linux x86_64 临时测试环境中执行，使用普通账号、KVM、Python 3.11+、Platform Tools 37.0.0+、Emulator 36.5.11+ 及 API 36 Google APIs x86_64 镜像。要求仅有回环网络，不透传 USB，不共享已有设备、用户目录或 ADB 服务。程序不会替用户更改虚拟化、系统权限、网卡或防火墙。解压后按包内说明运行 `python3 -I run_lab.py`。

执行器使用临时 HOME、独立端口、新建 AVD 和固定序列号。ADB 关闭 USB、mDNS 及自动模拟器扫描。只接受本次创建的进程持有的回环监听端口，核对 AVD 名称后才安装，拒绝覆盖已有应用。结束时卸载测试包并清理独立进程组和临时目录。强制中止后应由隔离环境的管理器销毁整个测试环境。

结果目录包含 `result.json` 和 `junit.xml`。成功时还会生成最后一屏 PNG，失败时仅在能确认目标包仍处于前台时截屏。退出码 0 为通过，1 为断言失败，2 为环境阻止或基础设施错误。可用 `appqa.test_report` 汇总 JUnit，用 `appqa.visual_diff` 对比同尺寸截图。准备阶段的 JVM 自检仅涵盖计数逻辑，不能证明原生 Activity 的行为。

### 设计依据及验证边界

- [Android 官方环境变量说明](https://developer.android.com/tools/variables)列出 SDK 和 AVD 目录设置。[AOSP 的 ADB 目录处理](https://android.googlesource.com/platform/packages/modules/adb/+/da537075677d85a6c3614020ee2fed893d191534/adb_utils.cpp#279)在 Windows 上通过系统 API 获取用户配置目录。仅改变环境变量无法可靠隔离该目录，工作台选择在此平台只准备工程。
- [Android 官方模拟器命令行](https://developer.android.com/studio/run/emulator-commandline)和 [ADB 手册](https://android.googlesource.com/platform/packages/modules/adb/+/refs/heads/main/docs/user/adb.1.md)说明无窗口运行、端口和设备选择。[ADB 服务初始化](https://android.googlesource.com/platform/packages/modules/adb/+/refs/heads/main/client/main.cpp#142)和 [mDNS 开关](https://android.googlesource.com/platform/packages/modules/adb/+/f4965b77c694689c08855076eaf983c8e88646f9/client/mdns_utils.cpp)是本地发现限制的依据。[Android 包管理器](https://android.googlesource.com/platform/frameworks/base/+/refs/heads/main/services/core/java/com/android/server/pm/PackageManagerShellCommand.java#3420)说明安装时禁止替换已有包的选项。
- 构建与验签遵循 Android 官方的 [AAPT2](https://developer.android.com/tools/aapt2)、[D8](https://developer.android.com/tools/d8) 和 [apksigner](https://developer.android.com/tools/apksigner) 文档。可选适配器参考 [Appium Python 测试示例](https://appium.io/docs/en/latest/quickstart/test-py/)。本机 UiAutomator2 7.1.2 驱动在会话初始化时会尝试调整 Android 隐藏 API 策略，因此默认执行器不调用它。
- 已在 Windows 上验证真实样例构建、JVM 自检、V3 验签、独立静态复核和执行器拒绝不兼容环境。UI 步骤、截图校验、Appium 适配、失败路径及 JUnit 输出通过测试替身验证。未在 Linux 真正启动模拟器或 Appium，会话兼容性和实际界面效果仍需专用环境验证。
