<p align="center">
  <a href="https://spirtxiaoqi7.github.io/Mindspace-Embodied-Shake-Exercise/"><img width="100%" alt="MESE Research，Mindspace 的看板娘戴着传感手套轻握橙色杯子" src="docs/assets/mese-cover.png"></a>
</p>

<h1 align="center">Mindspace - Embodied Shake Exercise</h1>
<p align="center"><b>MESE Research · 科研版 v0.1.0</b><br>把一次观测、一次动作和它造成的物理结果放在一起研究。</p>
<p align="center">
  <a href="https://spirtxiaoqi7.github.io/Mindspace-Embodied-Shake-Exercise/"><b>交互展示</b></a> &nbsp;·&nbsp;
  <a href="https://github.com/Spirtxiaoqi7/Mindspace-Embodied-Shake-Exercise/releases/download/v0.1.0/MESE.exe"><b>Windows EXE</b></a> &nbsp;·&nbsp;
  <a href="https://github.com/Spirtxiaoqi7/Mindspace-Embodied-Shake-Exercise/releases/download/v0.1.0/MESE-walkthrough.mp4">2 分钟操作视频</a> &nbsp;·&nbsp;
  <a href="https://github.com/Spirtxiaoqi7/Mindspace-Embodied-Shake-Exercise/releases/download/v0.1.0/MESE-synthetic.zip">仿真样本</a> &nbsp;·&nbsp;
  <a href="docs/README.en.md">English</a>
</p>

**模型说“握住”，手指动了，物体真的离开桌面了吗？** MESE 把语言和视觉模型接入可观察的物理环境。外部模型收到图像、关节和接触信息，提交一个动作，再从下一帧检查动作的结果。研究者也能戴着霍尔手套演示，或只接一根手指，其余通道继续模拟。

这项工作从 [Mindspace](https://github.com/Spirtxiaoqi7/Mindspace) 的本地桌面架构出发。首版研究三个问题：如何解释不单调的传感器信号，如何辨认接触与抓稳的差别，以及如何把一次失败保存为可复查的样本。**科研版**现已提供仿真、控制协议和采集工具。**应用版**计划加入面向日常环境的设备联动，目前没有独立发行包。

## 先看一次抓取

[![MESE 的 O6 右手工作台，握住圆罐时的关节反馈和信号曲线](docs/assets/grasp.png)](https://spirtxiaoqi7.github.io/Mindspace-Embodied-Shake-Exercise/#trace)

[打开 8.3 秒同步回放 →](https://spirtxiaoqi7.github.io/Mindspace-Embodied-Shake-Exercise/#trace)　[下载同一轮的 1,660 帧 →](https://github.com/Spirtxiaoqi7/Mindspace-Embodied-Shake-Exercise/releases/download/v0.1.0/MESE-synthetic.zip)

中指 **P07** 负责横摆，**P08** 感知近端，**P09** 随指托运动。P08 与 P09 联合估计三节屈伸，最终映射到 O6 的一个中指驱动。下表来自一次合成霍尔实验，后三列由不同环节产生。

| 时刻 | P08 计数 | P09 计数 | 中指目标闭合 | 物理反馈 | 圆罐离桌 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1.535 s · 经过峰值 | 1382 | 1303 | 49.51% | 47.62% | 0 mm |
| 2.400 s · 继续收拢 | 1637 | 1065 | 98.73% | 56.52% | 0 mm |
| 3.800 s · 对握抬升 | 1638 | 1056 | 99.88% | 63.45% | 64.8 mm |

第一行到第二行，指托读数下降了 238，近端仍在收拢。解码器结合标定曲线、相邻信号与时间连续性，保留过峰后的闭合趋势。物体挡住手指，反馈角度没有追到目标。**仅看 ADC、仅看目标角，都无法证明抓取成功。** [算法和时差反例](docs/hand-physics.md) · [逐帧数值](docs/assets/trace.json)

## 一套控制输入，两处物理实验

| G1 全身 · 固定骨盆 | 佩戴手 · 关节估计 |
|:---:|:---:|
| [![全身实验](docs/assets/whole.png)](docs/body.md) | [![佩戴手与中指通道](docs/assets/wearer.png)](docs/hardware.md) |
| 29 个身体关节，右腕搭载六轴 O6。验证关节限位、姿态与立柱接触。 | 点选手指查看传感器角色。16 路输入联动 21 个手部关键点。 |
| **O6 台架 · 碰撞复核** | **模型接口 · 观测与控制权** |
| [![碰撞几何与接触](docs/assets/hulls.png)](docs/hand-physics.md) | [![模型控制台](docs/assets/control.png)](docs/controllers.md) |
| 罐、方盒和球是自由刚体。可检查凸壳、接触、掉落和释放。 | 读取四个视角的 RGB-D，提交单步动作，检查冲突与预测误差。 |

全身与抓握台架共用右手六轴指令，各自求解动力学。台架的抬升由独立夹具提供，不能据此推断 G1 已学会移动、伸手或抓取。软件以 200 Hz 更新控制状态，G1 与 O6 台架分别以 800 Hz、1,600 Hz 进行物理子步计算。实际串口帧率单独测量。

## 从本机开始

**Windows x64**　下载 [MESE.exe](https://github.com/Spirtxiaoqi7/Mindspace-Embodied-Shake-Exercise/releases/download/v0.1.0/MESE.exe) 和 [SHA-256 清单](https://github.com/Spirtxiaoqi7/Mindspace-Embodied-Shake-Exercise/releases/download/v0.1.0/SHA256SUMS.txt)，双击运行。程序包含 Python、.NET 和模型，系统需要 [WebView2 Evergreen](https://developer.microsoft.com/microsoft-edge/webview2/#download)。首次展开、记录目录和打包方法见[桌面说明](docs/desktop.md)。

1. 在「O6 右手」选择圆罐、标准工况。在「数据采集」点「采集整轮」。等一轮结束，逐帧检查抬升与放回。
2. 在「感知设备」选中指试验设备。提示出现时，先看「设备原始」，再确认接入并看「控制输入」。切换到掉线试验，观察单路回退。真实端口首次接入需单独标定。
3. 改成 16 mm 偏位，重复第一步。对比是否掉落、是否仍接触、释放姿态与目标误差。两轮都可以导出。

<details>
<summary><b>从 Python 源码运行与导出 RGB-D</b></summary>

以下使用 Windows PowerShell 和 CPython 3.13。纯仿真启动参数关闭串口探测。省略 `--no-probe` 可在本机发现兼容设备。

```powershell
git clone https://github.com/Spirtxiaoqi7/Mindspace-Embodied-Shake-Exercise.git
cd Mindspace-Embodied-Shake-Exercise
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m mese --port 8848 --no-probe
```

打开 [127.0.0.1:8848](http://127.0.0.1:8848/)。在仓库目录打开第二个终端运行示例，使用 EXE 时可在 `examples.research` 后加 `--desktop` 自动定位当前实例。

```powershell
.\.venv\Scripts\python.exe -m examples.research discover
.\.venv\Scripts\python.exe -m examples.research manual
.\.venv\Scripts\python.exe -m examples.research vla --steps 4
```

把下载的仿真样本放在根目录。离线提取器校验记录后，按保存的物理状态重建图像。输出目录需为新目录。

```powershell
.\.venv\Scripts\python.exe -m examples.dataset MESE-synthetic.zip .work/rgbd --views hand side body wrist --stride 20 --limit 12
```

</details>

## 真实信号怎样接管

[![中指试验设备触发逐路提示，其余端口保持模拟](docs/assets/prompt.png)](docs/hardware.md)

在默认接线下，P01–03 为小指、P04–06 为无名指、P07–09 为中指、P10–12 为食指、P13–16 为拇指。实物接线顺序可以重排，导出仍保留物理端口编号。上图使用可复现的试验设备。

- 串口只读。程序先检查连续完整帧和每路电气表现，再询问是否启用有信号的端口。确认不会替代量程、方向和过峰标定。
- 只有同意且标定有效的通道进入控制。断线或失效时该路退回模拟，其他通道保持原有来源。同一设备恢复后要重新通过信号检查。
- 记录分别保存硬件原始包、进入解码器的输入、角色来源和最终目标。USB 采样与控制帧有各自的时钟。公开示例无真实串口数据。

[设备接入与标定](docs/hardware.md) · [混合输入截图](docs/assets/hybrid.png) · [记录格式与提取器](docs/dataset.md)

## 模型怎样控制

**VLA 是逐步闭环的主要入口。** MESE 提供可运行的协议和客户端，推理在外部进程完成。示例用确定性回调验证接口。当前版本不附权重、训练结果或实体执行器驱动。

| 调用方 | 提交内容 | 检查反馈 |
| --- | --- | --- |
| VLA | 根据图像、指令与本体状态返回当前动作 | 读取新一帧 RGB-D、关节与接触 |
| WAM | 动作与未来某一时刻的离桌高度预测 | 记录预测与实测仿真高度的绝对误差 |
| LLM | 结构化意图与强度 | 核对映射到手部的目标和实际姿态 |
| Agent | 任务标记、可选动作或软件事件 | 查询事件、控制归属与记录 |

一次动作必须引用当前运行与场景中的新观测。手部、身体、台架升降分别分配控制权，跨域操作须同时通过检查。冲突返回 `409`，不静默抢占。传感器扩展包括用户选择启用的 IMU、GPS、雷达和视觉观测。红外与 Wi-Fi 接口当前记录软件事件。[接口规则与可运行示例](docs/controllers.md) · [Python 客户端](examples/client.py)

## 实验结果与失败边界

| 检查 | 本版结果 | 复查 |
| --- | --- | --- |
| 霍尔经过极点再回落 | 160 个合成案例。真值超过 85% 的 6,880 个样本中，误判为低于 30% 共 0 次。单通道线性对照为 5,437 次 | [过峰实验](evidence/hand-decoder.json) |
| P08 与 P09 不同步 | 1,024 组时差试验。10 组平均绝对误差超过 5 个百分点，最差单帧误差 33.19 个百分点 | [时差实验](evidence/hand-skew.json) |
| 标准与小扰动抓放 | 合成 ADC 输入 109,515 帧。60 次标准、60 次小扰动均满足严格放回判据 | [120 轮明细](evidence/hand-regression.json) |
| 掌心初始横向偏移 16 mm | 直接给六轴指令。球掉落、罐仍接触、盒侧躺，稳定释放 1/3，含姿态要求 0/3 | [27 项机械对照](evidence/hand-contact.json) |
| 模型与渲染 | 抽检 249 帧、1,766 个受力标记。接触中点到显示手面距离最大 1.165 mm | [碰撞体](evidence/hand-geometry.json) · [显示几何](evidence/hand-render.json) |
| G1 身体关节 | 58 次上下限测试，求解警告 0 次，最大瞬时自穿入约 1.61 mm | [全身复核](evidence/body_validation.json) |

这些数值只描述所列仿真条件。O6 的 URDF 连杆总质量与标称整机质量存在差异，仿真接触力不能当作实物负载指标。控制目标、姿态估计与实测角度分别记录。[复现方法与已知限制](docs/validation.md)

## 研究与维护

[架构和扩展点](docs/architecture.md) · [维护入口](AGENTS.md) · [交互检查日志](evidence/desktop.json) · [模型来源和第三方许可](THIRD_PARTY_NOTICES.md) · [概念封面创作说明](docs/assets/illustration.md)

科研版以本机服务作为状态来源，前端只显示已提交的快照。不同设备、解码器、模型适配器与数据采集模块可独立测试。提交实验时请附可复现的条件、失败样本和指标定义。封面为概念插画，界面截图和视频均来自运行中的科研版。
