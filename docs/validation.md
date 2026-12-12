# 怎样复核 v0.2.0 科研版

[返回项目](../README.md) · [桌面操作视频](https://github.com/Spirtxiaoqi7/Mindspace-Embodied-Shake-Exercise/releases/download/v0.2.0/MESE-walkthrough.mp4) · [展示页操作视频](https://github.com/Spirtxiaoqi7/Mindspace-Embodied-Shake-Exercise/releases/download/v0.2.0/MESE-site.mp4) · [仿真样本](https://github.com/Spirtxiaoqi7/Mindspace-Embodied-Shake-Exercise/releases/download/v0.2.0/MESE-synthetic.zip)

## 先确定指标属于哪一层

| 层 | 可核对的现象 | 不能从中推出的结论 |
| --- | --- | --- |
| 线路与帧 | 串口完整帧、设备包时间、每个端口的原始 ADC 范围 | 静止输入无法单独证明哪一节弯曲、方向是否正确 |
| 解码 | 合成的手指闭合真值、估计值、折返与时差误差 | 估计角度不等于经过外部量具验证的关节真值 |
| 控制 | 一次动作是否被接受、对应哪帧、当前由谁控制 | 已接受的指令未必达到目标位置 |
| 几何 | 受力点、显示面、凸壳、自碰撞、瞬时重叠 | 画面看起来接触不等于真实力传感器有读数 |
| 任务 | 按明确定义的抬升、掉落、稳定放回和姿态判据计分 | 固定夹具上的成功率不能代表机器人全身抓取成功率 |

## 桌面交互

[视频](https://github.com/Spirtxiaoqi7/Mindspace-Embodied-Shake-Exercise/releases/download/v0.2.0/MESE-walkthrough.mp4)来自 Windows x64 单文件程序的隔离测试实例。测试通过 WebView2 的调试通道点击实际界面、拖动滑块、按键、导出文件并检查返回值。设备部分使用试验设备。圆点和点击环只出现在验证视频里。

| 视频时间 | 操作和检查 |
| --- | --- |
| 00:00–00:24 | 隔离桌面启动器、初始静止、单步与键盘焦点、五个关节组、立柱触碰与解除 |
| 00:24–00:55 | 单轮演示、手动停止、采样与回转、三个物体、四个工况、碰撞几何与佩戴手 |
| 00:55–01:16 | 逐路选择、手动信号、改线、拒绝及接受提示、单路掉线与恢复、旧量程提示 |
| 01:16–01:45 | 取消、自动采集、中指实时跟随、手动取点、横摆、配置导入导出 |
| 01:45–02:07 | 四个相机视角、观测授权、动作错误、四类适配器、控制权冲突、预测 |
| 02:07–02:29 | 自定义和整轮采集、打开记录后静止、单步与倍速回放、退出回放、导出清单与摘要检查 |

[桌面日志](../evidence/desktop.json)记录 286 个操作与画面检查点、91 项通过的断言、5,706 个捕获帧和 0 条意外页面或网络错误。视频根据捕获时刻编码成 24 fps，时长约 149 秒。主动构造的占用冲突须返回 409，已单独断言。相机测试还用已知平面检查深度反投影，见 [test_rgbd.py](../tests/test_rgbd.py)。

[展示页](https://spirtxiaoqi7.github.io/Mindspace-Embodied-Shake-Exercise/)使用另一组[浏览器测试](../tools/site_check.py)。[结果](../evidence/site.json)覆盖 89 次点击、全身接触的三个状态、装配图的四个视角与七组零件、WebGL 回退、键盘切换、曲线拖动、尾帧重播、11 张桌面截图、4 个时间锚点和 11 种视口宽度。其中 390、780 和 1280 像素还检查了跳帧后视频与按钮是否同时可见。录屏覆盖桌面交互，屏宽回归另存截图。

## 手套与标定

- [装配校验器](../tools/verify_hand.py)读取真实 STL、3MF、GLB 和载板焊盘，检查 50 个闭合网格及摆放、各端口所属零件、R1 的电源与信号网络。KiCad 10.0.8 按工程现有配置复核，ERC 无报告项，DRC 无违规、无未连接焊盘、无封装错误。H16 在 XIAO ESP32C3 目标上编译通过。以上验证的是工程文件和构建结果。
- [标定回归](../tests/test_guidance.py)使用 50 Hz 独立分帧信号，模拟 200 Hz 仿真时钟。比较通过前后的来源、目标、佩戴手关节点和 O6 解算反馈。负例包含只有静止读数、到时前只停留半秒、缺少同指参考、信号中断和过期点击。
- [混合输入测试](../tests/test_hybrid.py)另测尚未同意接入时的旧曲线越界。试验设备输入、USB 实测和模拟源分别标注。公开回归没有把静止串口数据算作动态手势精度或佩戴试验。

## 在独立环境重跑

发布前在 Windows x64 上从暂存文件创建干净目录，使用 CPython 3.13、Node 24 和新虚拟环境执行。共 90 项自动化测试。源代码与桌面交互测试都可禁用真实串口。浏览器测试在 Windows 选用 Edge，其他系统使用 Playwright Chromium。相机需要 OpenGL 上下文。

首次用软件 OpenGL 渲染时，着色器初始化可能耗尽两秒观测有效期。VLA 示例丢弃超时的第一帧，在策略调用前重新读取一次。连续两次超时会终止该次调用，不重发动作。碰撞覆盖层的圆周坐标由三角函数生成，跨平台复核允许相差最多 4 个浮点表示间隔。结构、类型、尺寸仍要求一致。

```powershell
python -m pip install -r requirements-dev.txt
python -m pip check
python -m ruff check .
python -m ruff format --check .
python -m unittest discover -s tests -v
python tools/interaction.py --out .work/ui
python tools/interaction.py --cpu --size 1100x720 --out .work/ui-cpu
python tools/verify_hand.py
python -m tools.hand_package
python -m tools.build_contact
python tools/site_check.py --out .work/page
```

验证 [Windows 打包](desktop.md)和成品的交互时，普通桌面会话与测试会话使用不同的临时目录。以下命令使用本机独立调试端口。

```powershell
python desktop/package.py --check
python tools/interaction.py --desktop dist/MESE.exe --out .work/exe
```

## 对照同一轮记录

同时下载 [EXE](https://github.com/Spirtxiaoqi7/Mindspace-Embodied-Shake-Exercise/releases/download/v0.2.0/MESE.exe)、[操作视频](https://github.com/Spirtxiaoqi7/Mindspace-Embodied-Shake-Exercise/releases/download/v0.2.0/MESE-walkthrough.mp4)、[展示页视频](https://github.com/Spirtxiaoqi7/Mindspace-Embodied-Shake-Exercise/releases/download/v0.2.0/MESE-site.mp4)、[样本 ZIP](https://github.com/Spirtxiaoqi7/Mindspace-Embodied-Shake-Exercise/releases/download/v0.2.0/MESE-synthetic.zip)、[图纸包](https://github.com/Spirtxiaoqi7/Mindspace-Embodied-Shake-Exercise/releases/download/v0.2.0/MESE-right-hand.zip) 和 [SHA256SUMS.txt](https://github.com/Spirtxiaoqi7/Mindspace-Embodied-Shake-Exercise/releases/download/v0.2.0/SHA256SUMS.txt) 到 `dist`。从仓库根目录执行以下命令。

```powershell
python -m tools.release_check dist
python -m examples.dataset dist/MESE-synthetic.zip .work/samples --stride 10
```

检查器逐个校验分发文件和同一版本的图纸包条目，核对样本没有真机包、用户观测或模型控制事件，逐帧对比 ZIP 与[网页曲线](assets/trace.json)。本次发布的 `frames.jsonl` 解压内容 SHA-256 为 `b6c0c47ccd89cd390ba9e55ea2be327e526c10669fc35353d0a854d4f87614ae`。用以下命令生成**新**的标准合成回合。会话号和本机时间会变化，因此新采集包的文件摘要会不同。

```powershell
python -m tools.build_trace --episode .work/new.zip --out .work/replay
```

采集包含 1,660 个 5 ms 控制帧，记录区间为 [0, 8.3) 秒。网页画面按每 10 个控制帧渲染一次，曲线保留全部控制帧。独立几何复核的 1,659 帧对应跳过下一回合复位帧的另一组直接控制实验。

## 模型与反例

- [O6 物理报告](hand-physics.md)提供每组条件、判据、复现命令和原始证据入口。空手闭合时，非相邻网格有相交的控制帧由关闭自碰撞时的 886 降至当前设置下的 0。该比较只覆盖指定姿态序列。
- [G1 全身报告](body.md)包括固定骨盆、右腕安装、关节限位、自碰撞瞬态和立柱接触。全身与桌面台架具有独立的物理状态。
- [解码器频率试验](../evidence/hand-decoder.json)中，同一个快速动作脚本在 55 Hz 下平均绝对误差为 4.204 个百分点，在 200 Hz 下为 1.875 个百分点。提高控制刷新率无法补回硬件未采集的点。[设备协议](hardware.md)区分控制频率、USB 新包率和图形刷新率。
- [接口测试](../tests/test_examples.py)调用真实本机 HTTP 接口与仿真相机，策略为示例回调。接入外部模型后应单独报告模型版本、观测延迟、控制来源与任务结果。

公开例子不含个人传感记录、真实执行器动作或训练日志。概念插画与程序实际画面分别标注。
