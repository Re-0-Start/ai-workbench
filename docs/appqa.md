# 应用测试与发布检查

`appqa` 提供八个操作。它们使用工作区内已有的构建产物、报告和截图。工具不会枚举设备、拉起模拟器、连接手机或安装应用。只有 `appqa.flutter_test` 执行经授权的项目代码。

## 读报告

每次调用都生成 `appqa.json`，返回值的 `report` 指向该文件。除环境检查外，可以用 `verdict` 判断下一步。

| 值 | 含义 | 下一步 |
|---|---|---|
| `pass` | 本次可执行的检查均满足指定条件 | 继续其他验收项 |
| `review` | 有待确认项、数据不完整或没有执行可见用例 | 逐条核对 `findings[].action` |
| `fail` | 发现明确不匹配、验签不通过、测试失败或差异超限 | 按 `findings[].code` 定位并复测 |

文件损坏、格式错误、工具缺失或执行超时会产生调用错误，不能作为通过依据。包标识与期望值严格区分大小写。发布前应从受信记录提供 `expected_sha256`，包内自带的摘要无法独立证明来源。报告中的包名、文件名和用例名来自输入，应当作为数据处理。工具不保留完整控制台日志、XML 错误正文和 plist 用途说明。输入名称仍可能包含个人信息，请使用去标识化的用例名。

## 操作和参数

下表中的 JSON 为操作的参数对象。示例文件名可替换为当前工作区内的相对路径。

| 操作 | 参数示例 | 可核对内容 |
|---|---|---|
| `appqa.readiness` | `{}` | 返回 `available` 和 SDK 版本。仅检查工具文件、缓存入口和 Pillow 是否可发现，未运行项目 |
| `appqa.android_manifest` | `{"src":"AndroidManifest.xml","device_api":33,"allowed_permissions":["android.permission.INTERNET"]}` | 文本清单中的应用标识、权限、最低和目标 API、调试标记 |
| `appqa.apk` | `{"src":"release.apk","expected_id":"dev.example.reader","device_api":35,"device_abis":["arm64-v8a","armeabi-v7a"]}` | APK 文件 SHA-256、ZIP CRC、包标识、版本、权限、原生库架构、已验证的签名方案和证书指纹 |
| `appqa.ipa` | `{"src":"Reader.ipa","device_os":"17.4","device_family":1}` | 主应用的版本、最低系统、设备族、程序文件、隐私说明键和主应用隐私清单中的跟踪声明 |
| `appqa.msix` | `{"src":"Reader.msix","device_os":"10.0.22631.0","expected_arch":"x64"}` | MSIX 或 AppX 的 Identity、目标系统、能力声明、入口文件及数据块哈希 |
| `appqa.test_report` | `{"src":"TEST-Reader.xml"}` | 导入 JUnit XML、Visual Studio TRX 或 Flutter 每行一个事件的 JSON 流 |
| `appqa.flutter_test` | `{"project":"reader","timeout_seconds":180}` | 在已授权项目中调用本机 Flutter SDK，运行 `test/` 下的单元和组件测试 |
| `appqa.visual_diff` | `{"baseline":"before.png","candidate":"after.png","threshold":3,"max_changed_ratio":0.001,"ignore":[{"x":0,"y":0,"width":300,"height":24}]}` | 返回变化范围、像素数、比例、最大通道差及差异蒙版 `diff` |

### Android

清单检查列出所有声明的权限，包括 `uses-permission-sdk-23`。省略 `allowed_permissions` 只列出清单，空数组表示不允许声明任何权限。它不推断运行时授权，也不按 API 级别过滤声明。源清单可能由 Gradle 合并或补充，建议用合并后的清单或最终 APK 复查。设备 API 只和最低 API 比较，`target_sdk` 用于记录。参考 [Android 权限声明](https://developer.android.com/guide/topics/manifest/uses-permission-element) 和 [SDK 级别](https://developer.android.com/guide/topics/manifest/uses-sdk-element)。

APK 调用本地 [AAPT2](https://developer.android.com/tools/aapt2) 与 [apksigner verify](https://developer.android.com/tools/apksigner)。`expected_signer_sha256` 是预期签名证书的 64 位十六进制 SHA-256，匹配任一返回的签名证书。`expected_sha256` 针对整个文件。这两个值不可混用。未提供证书指纹时，签名验证只体现 SDK 工具的校验结果。当前处理单个 APK，分包需复核完整集合。实际安装还受设备硬件、系统策略及依赖限制。

### iOS 和 Windows

- IPA 仅读取主应用 `Payload/*.app/Info.plist` 及其根目录的 `PrivacyInfo.xcprivacy`，支持 XML 和二进制 plist。`privacy_tracking` 为 `null` 表示未取得有效布尔值。`device_family` 用于核对显式声明。未读取配置描述文件，未验证 Apple 签名、系统授权和第三方组件声明。详见 [Info.plist](https://developer.apple.com/documentation/bundleresources/information-property-list)、[最低系统版本](https://developer.apple.com/documentation/bundleresources/information-property-list/minimumosversion) 和 [隐私清单](https://developer.apple.com/documentation/bundleresources/privacy-manifest-files)。
- Windows 根据 [包标识](https://learn.microsoft.com/en-us/uwp/schemas/appxpackage/uapmanifestschema/element-f-identity)、[BlockMap 算法](https://learn.microsoft.com/en-us/uwp/schemas/blockmapschema/element-blockmap) 和 [Block 格式](https://learn.microsoft.com/en-us/uwp/schemas/blockmapschema/element-block) 核对每个未压缩的 65536 字节块，最后一块允许更短。支持 SHA-256、SHA-384 和 SHA-512，并检查文件长度、块数量和载荷覆盖范围。`expected_arch` 与清单字段严格匹配。未评估架构模拟、包依赖、证书链、安装策略或安装后的桌面交互。仅接收单包，不接收 bundle。
- 两类包的签名资源仅检查是否存在，`signature_verified` 均为 `null`。即使其他检查均通过，结论仍会保留 `review`，需要在相应目标环境完成验证。

### 测试执行和导入

`appqa.test_report` 从实际用例计算 `counts`，保留前 50 个失败或错误用例、耗时最长的 10 个非跳过用例。耗时单位为毫秒。未记录耗时的用例不参与速度排序。导入单份报告时请使用 `.xml`、`.trx`、`.jsonl`、`.ndjson` 或 `.json`。参考 [Android 测试报告位置](https://developer.android.com/studio/test/command-line)、[JUnit XML 格式](https://docs.gitlab.com/ci/testing/unit_test_reports/)、[.NET VSTest](https://learn.microsoft.com/en-us/dotnet/core/tools/dotnet-test-vstest) 和 [Dart JSON 事件协议](https://github.com/dart-lang/test/blob/master/pkgs/test/doc/json_reporter.md)。

`appqa.flutter_test` 要求单独授予工作区可信输入权限。准备好 Windows x64 Flutter SDK、已缓存的依赖、`pubspec.yaml`、`test/`、`.dart_tool/package_config.json` 和 `.dart_tool/package_graph.json`。操作固定调用缓存的 Flutter 工具，使用 `test --machine --no-pub --concurrency=1 test`，取消启动版本检查和统计上报。它不会调用下载依赖、构建安装包或设备集成测试的命令。测试超时可设 15 至 900 秒。结果同时检查退出码和完整结束事件。参考 [Flutter 测试分类](https://docs.flutter.dev/testing/overview)。

授权前应审查项目、依赖、构建钩子及测试代码。它们以当前用户权限运行，可能写入构建缓存并执行自己的文件、进程或网络操作。测试进程没有系统级隔离。处理未知来源时请选择导入现成的测试报告。

### 视觉回归

建议用相同视口、主题、缩放、设备像素比和字体导出无损 PNG。支持单帧 PNG、JPEG、WebP。两张图须同尺寸，工具不会自动缩放。按 [Pillow 预乘透明度](https://pillow.readthedocs.io/en/stable/handbook/concepts.html) 计算四通道最大绝对差。通道差严格大于 `threshold` 的像素计为变化，忽略区域的并集从分母中扣除。比例上限 `0.001` 意味着允许 0.1% 的有效像素改变。默认要求完全一致。

差异蒙版中红色为变化，蓝色为忽略，深灰为其余区域。`bounds` 使用左闭右开的 `[left, top, right, bottom]` 像素范围，无差异为 `null`。蒙版不保留原截图。动画、时钟、光标等动态内容可使用小范围忽略矩形。像素变化仍需结合界面语义判断。

## 边界与复验

- 应用包文件最多 1 GiB，声明展开大小合计最多 2 GiB，最多 60000 个条目。支持单卷 ZIP 和标准固定目录 ZIP64。仅流式读取包内容，拒绝越界路径、异常重名、加密和不支持的压缩方法。清单和 plist 最多 4 MiB，BlockMap 最多 8 MiB。
- 报告与进程输出最多 16 MiB，测试用例上限 50000。截图每张上限 48 MiB、1600 万像素，最多 100 个忽略矩形。
- 在模块根目录运行 `python -X utf8 -m unittest tests.test_appqa -v` 执行离线样例。设置 `APPQA_SDK_TESTS=1` 加测 Android SDK 生成的无签名与临时签名 APK，以及 MakeAppx 打包的 MSIX。设置 `APPQA_FLUTTER_TESTS=1` 加测临时 SDK 副本中的真实 Flutter 组件断言成功和失败路径。后者依赖当前 SDK 的预装包归档，需预留临时磁盘空间。所有测试只使用新建样例，测试结束自动释放临时目录。
