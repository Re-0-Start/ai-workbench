# 从论文想法到可运行的图像实验

三个离线模块分别处理细颗粒噪声、孤立彩点和不均匀照明。第一个模块在输入图上拟合小型回归模型，另外两个采用确定性的图像算法。它们都能被工作流直接调用。运行时只需要 NumPy 和 Pillow，无需联网、下载权重或提供清晰训练集。

## 怎么用

在工作台根目录打开 PowerShell。第一条命令生成实验报告、对照图和四张可复用的样例图。第二条将同一组样例交给三个公开接口，再用 `visual.compare` 独立计算误差并生成差异图。

```powershell
python wb.py run frontier.benchmark
python wb.py flow examples/frontier/validate.json
```

也可单独调用。以下路径对应随包样例。将 `src` 换成工作目录内的照片即可处理自己的图。非英文路径建议使用 UTF-8 参数文件并传入 `--params`。

```powershell
'{"src":"examples/frontier/noisy.png","max_delta":80}' | python wb.py run frontier.blind_denoise --stdin
'{"src":"examples/frontier/speckles.png","tolerance":36}' | python wb.py run frontier.peer_repair --stdin
'{"src":"examples/frontier/dim.png","max_gain":3.5}' | python wb.py run frontier.relight --stdin
'{"src":"examples/frontier/reference.png","seed":7}' | python wb.py run frontier.benchmark --stdin
```

最后一条命令将输入视作**清晰参考图**，先模拟退化，再计算修复误差。自选图长边最多保留 384 像素，缩放后短边须至少 8 像素。报告只包含这张图的六组比较，不输出合成样例通过标记。手里只有一张已损坏照片时，直接调用对应修复模块。

| 观察到的问题 | 建议操作 | 如何检查结果 |
| --- | --- | --- |
| 平滑区域有独立颗粒噪声 | `frontier.blind_denoise` | `model` 保存本图回归系数和样本数。`stats.restored_pixels` 是因偏差太大而保留的像素数。减小 `strength` 可保留更多原始细节。 |
| 稀疏黑白点或彩色坏点 | `frontier.peer_repair` | `mask` 白色区域是实际改动过的像素。检查标点、星点和细线，增大 `tolerance` 可降低对颜色差异的敏感度。 |
| 局部阴影、光照斑驳 | `frontier.relight` | `illumination` 是估计的照明图。`radius` 控制平滑半径，`max_gain` 限制暗处噪声放大。高光过渡有光晕时降低 `strength`。 |

输入支持静态、不透明的 RGB、灰度或调色板 PNG、JPEG、WebP，按 EXIF 方向校正。单文件上限 48 MiB，单边 8 到 8192 像素，总计最多 850 万像素。输出为 8 位 RGB PNG，剔除元数据。真实透明度、动画、16 位 PNG 与 CMYK 需要先转换。处理直接使用编码后的通道值，不进行 ICC 色彩管理或线性光转换。修改结果写入新的运行目录。

## 论文依据与实现边界

1. **单图自监督降噪**。Liu 等在 [Nature Astronomy 9, 608–615，2025 年 2 月 21 日，DOI 10.1038/s41550-025-02484-z](https://www.nature.com/articles/s41550-025-02484-z) 中提出对去噪后偏差过大的像素恢复原值。这里借用该保护思路，预测部分参考 [Batson 和 Royer 的 Noise2Self，ICML 2019，PMLR 97，524–533](https://proceedings.mlr.press/v97/batson19a.html) 的分组盲点原则。把像素按行列奇偶分为四类，每类再交替分为两折。每折只用同类另一折的目标拟合岭回归。预测特征来自其他奇偶类的邻域，边界采用镜像延拓。总训练点最多 65,536 个。预测后以默认 0.85 的权重与输入混合，若任何通道预测偏差大于 80 则原样保留。仅原始候选预测满足这里的盲点条件，混合和保护步骤会读取中心值。未训练论文所用的 Self2Self 神经网络，也未验证天文观测量的保真度。

2. **孤立彩点修复**。Rashid 等在 [Scientific Reports 16, 23421，2026 年 4 月 14 日，DOI 10.1038/s41598-026-46589-5](https://www.nature.com/articles/s41598-026-46589-5) 中利用模糊度量和相似邻域判断是否切换到修复操作。本实现采用较简单的 RGB 最大通道差。内部像素在八邻域中至少有两个相似邻居时保留，边界至少需要一个。对其余位置选取接近逐通道中位数的实际邻居作为锚点。同色组至少三个像素且替换值与原值偏差足够大时才用组内平均颜色修复。未实现原文的模糊度量和增强平均滤波。聚集噪点和真实细小亮斑可能被误判。

3. **低光校正**。Wu、Di、Huang 在 [Scientific Reports 16, 35400，2026 年 7 月 31 日，DOI 10.1038/s41598-026-64604-7](https://www.nature.com/articles/s41598-026-64604-7) 中用乘性照明模型分离光照和反射信息，并用结构与纹理权重及 ADMM 优化。轻量实现保留乘性假设，用最大颜色通道的局部均值、平均绝对偏差及两种尺度的平滑估计照明。照明值至少为当前最大通道值，三通道共用增益 `clip((220 / illumination)^strength, 1, max_gain)`，默认半径 16、指数 0.8、增益上限 3.5。未求解论文的变分模型。大面积深色物体可能被当成阴影，过曝或纯黑区域中丢失的信息无法恢复。

这些论文是设计线索。以下数字来自本地原型，均未复现原文实验、进行人类偏好测量或验证实际摄影数据的普适性。Scientific Reports 和 Nature Astronomy 为 Nature Portfolio 旗下不同期刊。

## 可复现实验

[原始报告](../examples/frontier/report.json) 记录算法参数、论文链接、运行库版本和每组 RGB 误差。[七步校验流程](../examples/frontier/validate.json) 可独立复查导出的 [港湾参考图](../examples/frontier/reference.png) 以及 [高斯噪声](../examples/frontier/noisy.png)、[脉冲噪声](../examples/frontier/speckles.png)、[不均匀低光](../examples/frontier/dim.png) 三种退化图。

默认随机种子为 `20261215`。三张 224 × 144 常规合成图分别包含港湾轮廓和细小窗格、连续彩色波纹、几何色卡。每张分别施加三种退化，各两个强度，共 18 组。另用真实内容为逐像素随机纹理的图做 6 组压力测试。该样例故意违背邻域相似假设。默认偏差阈值根据该组合成图在 62、80、96、255 中选为 80，在强噪声残留和低噪声细节损失间折中。此处属于开发集结果。

| 操作与模拟退化 | 对照基线 | 比退化输入平均提高 | 比基线平均提高 | 同时优于两者 |
| --- | --- | ---: | ---: | ---: |
| 单图降噪，独立高斯噪声标准差 12、24 | 3 × 3 二项式模糊 | 7.02 dB | 3.63 dB | 6/6 |
| 孤立彩点修复，3%、10% 像素随机替换 | 3 × 3 逐通道中值滤波 | 16.24 dB | 3.55 dB | 4/6 |
| 低光校正，空间变化光照系数下界 0.32、0.16 | 全图最大通道伽马 0.55，按比例调整 RGB | 7.60 dB | 2.88 dB | 5/6 |

噪声加入后圆整并限制到 0–255。脉冲中黑白各占四分之一，其余为随机 RGB。低光模拟采用随机中心的径向照明场，保留局部亮区。所有方法接收相同退化图，清晰图仅用于造样与评分。按各通道像素差计算 MAE、MSE，`PSNR = 10 log10(255²/MSE)`。完全一致时 MSE 为 0，PSNR 记为 `null`。汇总对有限的成对 dB 差值取算术平均，并记录有效对数。`synthetic_pass` 仅表示在六组常规样例中对输入和基线的平均差值均为正，且过半数样例的 MSE 同时低于两者。

**反例同样重要。** 压力测试中单图降噪、彩点修复相对原始退化输入的平均 PSNR 分别下降 4.87 和 5.25 dB。低光校正提高 9.44 dB。两种去噪器都可能把合法的随机纹理当成噪声，处理织物、高密度细线或像素艺术时建议保留原图并放大检查。常规组里，连续波纹的两组脉冲噪声也都由简单中值滤波取得更低误差。

![默认种子的港湾与随机纹理高强度退化对照，列依次为退化、基线、原型和参考图](../examples/frontier/preview.png)

[补充种子结果](../examples/frontier/additional_seeds.json) 使用 7、17、29、43、71 重跑同一套场景生成器。三个模块相对基线的常规组平均差值依次为 +3.62、+3.79、+2.82 dB，同时优于输入与基线的次数依次为 30/30、25/30、27/30。额外种子只检验模拟随机性的影响，仍然复用相同场景设计。可按以下命令重跑。

```powershell
foreach ($seed in 7,17,29,43,71) {
    @{seed=$seed} | ConvertTo-Json -Compress | python wb.py run frontier.benchmark --stdin
}
python -X utf8 -m unittest tests.test_frontier -v
```
