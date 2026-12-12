<p align="center">
  <a href="https://spirtxiaoqi7.github.io/Mindspace-Embodied-Shake-Exercise/"><img width="100%" alt="MESE 概念插画，Mindspace 的看板娘正在感受手中的橙色杯子" src="docs/assets/mese-cover.png"></a>
</p>

<h1 align="center">Mindspace - Embodied Shake Exercise</h1>

<p align="center"><strong>能思考，能接触，能行动。</strong></p>
<p align="center">MESE 是 Mindspace 的具身智能研究项目。我们希望让语言模型拥有可以感知和控制的身体，<br>在行动中理解环境，再根据行动的结果作出下一次判断。</p>

<p align="center">
  <a href="https://spirtxiaoqi7.github.io/Mindspace-Embodied-Shake-Exercise/"><strong>探索研究项目</strong></a>　·　
  <a href="https://spirtxiaoqi7.github.io/Mindspace-Embodied-Shake-Exercise/#body">全身接触实验</a>　·　
  <a href="https://spirtxiaoqi7.github.io/Mindspace-Embodied-Shake-Exercise/hand/">右手图纸</a>　·　
  <a href="docs/controllers.md">接入模型</a>　·　
  <a href="https://github.com/Spirtxiaoqi7/Mindspace-Embodied-Shake-Exercise/releases/download/v0.2.0/MESE.exe">Windows 科研版</a>　·　
  <a href="docs/README.en.md">English</a>
</p>

<p align="center">
  <img alt="Research edition" src="https://img.shields.io/badge/MESE-Research-14796e?style=flat-square">
  <img alt="Release" src="https://img.shields.io/github/v/release/Spirtxiaoqi7/Mindspace-Embodied-Shake-Exercise?style=flat-square&color=bd511c">
  <img alt="Python 3.13" src="https://img.shields.io/badge/Python-3.13-3b6484?style=flat-square">
  <a href="https://github.com/Spirtxiaoqi7/Mindspace-Embodied-Shake-Exercise/actions/workflows/research.yml"><img alt="Research CI" src="https://github.com/Spirtxiaoqi7/Mindspace-Embodied-Shake-Exercise/actions/workflows/research.yml/badge.svg"></a>
</p>

## 当模型说「我碰到了」，它依据的是什么？

想象一只手停在杯子旁边。相机能看见杯子，手指也收拢了。此时，手里可能握着杯子，可能只碰到了杯沿，也可能什么都没抓住。要决定接下来是抬起手臂、调整握姿，还是重新观察，模型需要知道刚才那个动作究竟改变了什么。

[Mindspace](https://github.com/Spirtxiaoqi7/Mindspace) 探索语言模型如何在持续的交互中保留上下文。MESE 把这个问题带到物理环境里。**当身体是模型与世界交互的媒介，接触、受阻、滑落和松开都能成为下一次推理的依据。**

| 研究问题 | 我们想让模型学会什么 | 现在可以研究什么 |
| --- | --- | --- |
| **能思考** | 结合视觉、语言和身体状态理解任务，判断下一步 | 向外部模型提供带时间戳的观测，接收意图、动作或预测 |
| **能接触** | 区分接近、碰触、支撑和抓稳 | 同步观察 RGB-D、关节目标、实际姿态、接触对和物体运动 |
| **能行动** | 协调躯干、四肢与末端执行器，根据反馈修正动作 | 在固定骨盆的 G1 全身仿真里控制 29 个身体关节和右腕上的六轴 O6 |

## 从全身看一次接触

[![同一时刻的 G1 全身与右手特写，食指和中指接触立柱](docs/assets/body-touch.png)](https://spirtxiaoqi7.github.io/Mindspace-Embodied-Shake-Exercise/#body)

**保持手指指令不动，只把右肩俯仰目标从 −0.20 rad 改为 −0.27 rad。** 仿真中，食指和中指末节碰到立柱。恢复原来的肩部目标，两处接触解除。只看手指指令，三次状态完全一样。把肩、腕、手和环境放在一起，才能解释发生了什么。

[对照接近、触碰、离开三个状态](https://spirtxiaoqi7.github.io/Mindspace-Embodied-Shake-Exercise/#body) · [观察值](docs/assets/body-contact.json) · [复现实验](docs/body.md)

这组对照使用指定的肩部目标。接下来要研究的是，模型能否从观测中自行判断「已经碰到」，再决定怎样继续。**全身自主控制是长期方向。当前科研版提供仿真、模型接口和数据采集，推理接入外部模型。**

## 第一阶段 · 用一只右手研究感知与动作

手指弯曲的途中，磁场可能已经越过峰值。手指碰到物体以后，目标角度还会继续增大。一只手就能让我们同时研究两个问题，怎样从不完整的传感器信号恢复动作意图，以及怎样从物理反馈判断动作结果。

### 先认识这套装置

[![佩戴式右手采集器三维装配图，支持分组拆解、视角切换和单件下载](docs/hand/assembly.webp)](https://spirtxiaoqi7.github.io/Mindspace-Embodied-Shake-Exercise/hand/)

**佩戴手套采集动作，O6 在仿真中执行。** 两者之间是一套可替换的手势估计与映射。可以先接一根手指，其他通道保留模拟输入。也可以完全离线运行。

| 制作环节 | 图纸和源文件 |
| --- | --- |
| 看整手如何佩戴 | [交互拆装模型](https://spirtxiaoqi7.github.io/Mindspace-Embodied-Shake-Exercise/hand/) · [26 页装配图册](docs/hand/MESE-R73.pdf) · [物料与装配顺序](hardware/right-hand/) |
| 打印与配对 | [单盘 3MF](hardware/right-hand/MESE-R73.3mf) · [50 件 STL](hardware/right-hand/parts/) · [外廓尺寸](hardware/right-hand/parts.csv) · [霍尔、压盖与磁铁配对](hardware/right-hand/ports.csv) |
| 焊接与采集 | [R1 电路图](docs/hand/R1-schematic.pdf) · [KiCad 与制板文件](hardware/right-hand/carrier/) · [4067 引脚图](docs/hand/M96.png) · [XIAO 固件](hardware/right-hand/firmware/hall16_c3/) |
| 开始实验 | [完整硬件资料包](https://github.com/Spirtxiaoqi7/Mindspace-Embodied-Shake-Exercise/releases/download/v0.2.0/MESE-right-hand.zip) · [信号接入与标定](docs/hardware.md) · [交互回放](https://spirtxiaoqi7.github.io/Mindspace-Embodied-Shake-Exercise/#trace) |

### 同一根手指，三个信号

中指 **P07** 记录横摆，**P08** 与 **P09** 分别感知近端连杆和指托。两路共同估计三节屈伸，最终映射到 O6 的一个中指驱动。曲线过峰时，结合另一条仍然单调的实测曲线与运动历史，可以区分同一个读数对应的两个姿势。

| 佩戴手与逐路标定 | O6 与物体接触 |
| :---: | :---: |
| [![中指试验信号在标定后驱动佩戴手](docs/assets/following.png)](docs/hardware.md) | [![O6 与圆罐的接触](docs/assets/grasp.png)](https://spirtxiaoqi7.github.io/Mindspace-Embodied-Shake-Exercise/#trace) |

在这次合成信号实验里，P09 从 1303 降到 1065，中指目标闭合度却从 49.5% 上升到 98.7%。圆罐挡住了手指，关节反馈只有 56.5%。随后圆罐离开桌面。**读数、动作意图和动作结果是三种不同的信息。**

[拖动 8.3 秒记录看信号变化](https://spirtxiaoqi7.github.io/Mindspace-Embodied-Shake-Exercise/#trace) · [下载 1,660 帧合成样本](https://github.com/Spirtxiaoqi7/Mindspace-Embodied-Shake-Exercise/releases/download/v0.2.0/MESE-synthetic.zip) · [接触与偏位失败分析](docs/hand-physics.md)

## 让模型参与下一次判断

在 MESE 中，模型拿到一次观测，提交一个动作，再读取动作发生后的新观测。研究者可以把预测与结果放在同一个时间点对照，也可以把一次失败保存下来，换一个策略重新研究。

| 外部模型如何拿到信息 | 如何检查动作结果 |
| :---: | :---: |
| [![模型控制台里的视觉观测和动作接口](docs/assets/control.png)](docs/controllers.md) | [![按记录比较信号、手势和物体状态](docs/assets/playback.png)](docs/dataset.md) |

- **VLA** 是细粒度动作的主要接口。读取图像、语言任务与身体状态，输出单步关节或手部目标。
- **LLM** 可以提交结构化手势意图。让语言模型根据全身反馈持续修正高层决策，是后续研究重点。
- **WAM** 在提交动作时给出未来状态预测。当前例子比较物体的预测离桌高度与仿真结果。
- **Agent** 通过工具调用读取观测、提交动作。不同控制器申请同一身体部位时，工作台显式报告冲突。

[控制规则与示例](docs/controllers.md) · [Python 客户端](examples/client.py) · [RGB-D 和采集格式](docs/dataset.md) · [软件架构](docs/architecture.md)

## 接下来走向哪里

**从单手到全身。** 将手部形成的观测、控制和反馈接口扩展到头部、双臂、躯干与移动。研究同一个目标在身体姿态、视野和接触条件变化时，如何由语言模型与视觉动作策略共同完成。

**从仿真到真实环境。** 逐步接入使用者愿意提供的实体身体、环境传感器和设备控制器。让模型用观测核对行动，也能在判断失误时改变下一步。当前软件不含实体机器人执行器驱动，G1 全身与 O6 桌面抓取是两个独立的仿真场景。

**科研版优先。** 科研版开放实验环境、硬件参考和接口。未来的应用版会沿用这些接口，把感知和行动带入日常使用，目前尚未独立发布。

## 开始使用

[下载 Windows 科研版](https://github.com/Spirtxiaoqi7/Mindspace-Embodied-Shake-Exercise/releases/download/v0.2.0/MESE.exe) · [操作视频](https://github.com/Spirtxiaoqi7/Mindspace-Embodied-Shake-Exercise/releases/download/v0.2.0/MESE-walkthrough.mp4) · [版本与校验文件](https://github.com/Spirtxiaoqi7/Mindspace-Embodied-Shake-Exercise/releases/latest)

双击 `MESE.exe` 即可打开工作台和本机服务。点左上角的 MESE 标识，可创建「MESE 科研版」桌面启动器。打开后画面保持静止，按需开始实验。没有手套时可在「感知设备」选中指试验信号。接入真实手套后，已通过的端口可以直接驱动仿真，缺失端口继续模拟。

<details>
<summary><b>从 Python 源码运行</b></summary>

使用 CPython 3.13。下面以 Windows PowerShell 为例，`--no-probe` 启用纯仿真。连接串口时去掉该参数。

```powershell
git clone https://github.com/Spirtxiaoqi7/Mindspace-Embodied-Shake-Exercise.git
cd Mindspace-Embodied-Shake-Exercise
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m mese --port 8848 --no-probe
```

打开 [127.0.0.1:8848](http://127.0.0.1:8848/)。在项目目录另开一个终端运行示例，使用 EXE 时可在 `examples.research` 后加 `--desktop`。

```powershell
.\.venv\Scripts\python.exe -m examples.research discover
.\.venv\Scripts\python.exe -m examples.research manual
.\.venv\Scripts\python.exe -m examples.research vla --steps 4
```

示例使用本地回调检查接口。接入训练好的模型时，替换[策略回调](examples/research.py)。

</details>

## 参与研究

欢迎提交新的身体模型、传感器适配器、观测方法和可复现实验。尤其欢迎能解释模型为何判断错误的失败样本。请说明初始条件、输入来源、预期现象以及实际观测。

[桌面环境](docs/desktop.md) · [复现与实验边界](docs/validation.md) · [贡献与维护](AGENTS.md) · [模型与第三方来源](THIRD_PARTY_NOTICES.md) · [概念插画](docs/assets/illustration.md) · [Mindspace](https://github.com/Spirtxiaoqi7/Mindspace)
