# 采集、回放与离线样本

## 用 8.3 秒检查一次数据链路

在「O6 右手」选择圆罐和标准工况，进入「数据采集」并点「采集整轮」。可以在记录时旋转视角。结束后选择记录，点击一张缩略图，按单步键检查接触前后。也可以点顶栏「开始采集」，从任意状态开始，按停止键结束。

整轮动作重置手部台架，固定一倍速度，保留当前传感器曲线与已经接管的设备。一次完整记录包括 1,660 个 5 ms 控制帧，首帧在 0 ms，末帧在 8,295 ms。自定义采集按实际帧数保存。回放读取已存姿态，实时服务独立运行。相机预览按记录中的关节状态重建。

默认数据目录为 `%LOCALAPPDATA%\Mindspace\MESE\data\episodes`。每个记录使用一个 SQLite 文件。每 50 帧提交一次事务，写入线程单独运行。队列满或 I/O 失败会标记记录未完整结束。异常中断后，界面可读取已经提交的块。

## 导出格式

在记录详情选择「导出数据集」。ZIP 文件使用 `mese.episode/1` 格式。

| 文件 | 用途 |
| --- | --- |
| `manifest.json` | 任务、版本、物体工况、初始映射和曲线、主动轴顺序、单位、帧数、结束帧结果、`framesSha256` |
| `frames.jsonl` | 每行一个完整控制帧。含三维位姿、接触、输入来源、外部观测、控制权和当帧收到的全部设备包 |
| `signals.csv` | 按控制帧对齐的 16 路混合 ADC、来源、六轴解码与目标和实际反馈。实际反馈列取自手部台架 |
| `device.csv` | 有设备包时附加。每个新包一行，原始 16 路全部保留。`mode` 区分试验设备与串口 |

### 时间、来源与同步

* `run` 标识进程内的运行会话。`seq` 是递增的控制帧号。`epoch` 改变表示场景或回合边界，跨边界的动作引用失效。`cycle` 是手部模拟循环号。
* `simUs` 为手部仿真时钟，`hostUs` 为本机单调时钟。`elapsed` 表示当前动作进度，受倍速影响。`sampleUs` 是模拟采样时标。暂停时不推进控制帧，原始预览仍可更新。若暂停了自定义记录，暂停期间的预览数据不计入控制帧。
* `input.deviceFrames` 每步可能有零、一或多个新包。`id` 是本地接收编号。`seq` 在 H16 中由设备产生，ASCII 中由接收程序产生。`timeNs` 和 `arrivalNs` 分别是估计采样时刻与主机接收时刻，单位纳秒。硬件帧率以新包数和实际时间计算。ASCII 缺少设备序号，应用端连续并不能证明线上的包全部到齐。
* `adc`、`input.sources` 与 `input.deviceAdc` 按 P01–P16 排列。`roles` 和 `states` 按逻辑角色排列。第 i 个角色的物理端口为 `input.mapping[i]`，从 1 起算。`input.profileVersion` 变化时，该帧附带 `hardwareProfile`。
* `axes` 是手套解码，`target` 是控制权仲裁后的六轴目标。`world.measured` 表示台架六轴反馈，`body.hand` 表示全身右手六轴反馈。`body.target`、`body.q` 是 29 个关节的目标和实际角度，按清单顺序给出，单位为弧度。`wearer` 是佩戴手的关节估计，非测角真值。
* `world.poses` 的末项为物品位姿。坐标单位为米，姿态用 `qw, qx, qy, qz`。`world.height` 表示最低点与台面的非负间隙，单位为毫米。`placed` 为稳定释放，`uprightPlaced` 另外检查朝向。结果以结束帧为准。自行分析连续多轮时，应按 `cycle` 分组。
* `events` 为上一个观察间隔中产生的事件。模型动作的 `observation` 关联原始观测，`leases` 保留当前控制者。`observations` 保存本步所有新外部样本，`sensors` 仅保留仍在有效期内的最新值。相邻帧并不天然构成模型的输入输出对。

## 生成对齐的观测与目标

用[离线提取器](../examples/dataset.py)读取导出包。工具会先校验原始 JSONL、帧顺序和设备包数。输出目录必须尚未存在。下例使用 `session.zip` 作为文件名。

```powershell
python -m examples.dataset session.zip .work/samples --stride 10
python -m examples.dataset session.zip .work/rgbd --views hand side body wrist --stride 20 --limit 12
```

第一个命令只需标准库，默认每 10 个控制帧取一个样本。第二个需要与记录匹配的 MESE 和 MuJoCo 环境，输出四个视角的 RGB 和 16 位深度 PNG、内外参、逐文件校验值以及 `samples.jsonl`。样本保留原始帧下标、时刻、控制权、手与身体反馈、外部观测和接触。画面由记录状态离线渲染，不影响采集速率。

`mese.samples/1` 对齐的是同一时刻的状态和已应用目标。训练或评测时若需要动作引发的后续状态，应依据 `events` 中的观测引用重新配对，排除复位边界并声明时间间隔。本格式不宣称兼容 [LeRobot Dataset v3](https://github.com/huggingface/lerobot/blob/main/docs/source/lerobot-dataset-v3.mdx)。转换时还需定义 episode、task 和图像流索引。

## 复验

```powershell
python -m unittest discover -s tests -p test_archive.py -v
python -m unittest discover -s tests -p test_rgbd.py -v
```

第二组测试按[相机内外参](controllers.md#仿真相机标定)将四个初始视图右下角 30 × 40 个像素反投影回各自的支撑平面，检查高度绝对误差小于 0.5 mm。该项检验像素中心与深度定义的一致性，不衡量实体相机或机器人的精度。
