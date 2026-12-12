# 外部模型如何观察和控制 MESE

[Python 客户端](../examples/client.py)只依赖标准库。研究者在自己的进程中运行推理，把**一次观测对应的一次动作**交给本机仿真。MESE 提供观测、控制权管理、动力学、预测评分和采集。示例中没有模型权重、训练流程、轨迹规划或真实执行器驱动。

## 先跑通第一条回路

从仓库根目录执行。服务与示例可以使用不同的 Python 环境。先按仓库说明安装服务端依赖，在第一个终端启动纯仿真。

```powershell
python -m mese --no-probe --port 8848
```

在第二个终端运行示例。工作台初始静止，先用 `manual` 切入实时手动模式，随后再提交动作。切换模式会改变当前工作台的控制状态。

```powershell
python -m examples.research discover
python -m examples.research manual
python -m examples.research vla --steps 4
python -m examples.research wam
python -m examples.research agent
python -m examples.research llm --intent point --strength 0.7
python -m examples.research episodes
```

使用已打开的 [Windows 桌面版](desktop.md) 时，在子命令前加 `--desktop`。客户端会读取会话文件并核对服务的 `run`，无需猜测动态端口。也可以传入完整的本机地址。

```powershell
python -m examples.research --desktop discover
python -m examples.research --url http://127.0.0.1:8848 discover
```

核对 VLA 示例打印的三个序号，应该满足 `observationSeq ≤ acceptedAtSeq < feedbackSeq`。下一次回调直接使用上一次的反馈图像。若刚运行完另一个掌握同一控制域的示例，先等短期控制权到期。收到 409 时查看占用者与暂停状态，重新读取观测后再决定是否继续。

## 替换成自己的推理函数

[回调示例](../examples/research.py)以中心像素的颜色和深度检查图像是否进入了控制回路。`pinch-if-near` 仅是一条可读的条件规则，手掌自身或台面都可能被计入。这里的测试结果不代表物体识别或抓取成功率。

```python
from examples import Client
from examples.research import demo_policy, vla_steps

api = Client(client="lab-vla")  # 已运行 EXE 时改用 Client.desktop(client="lab-vla")
spec = api.discover()
print(spec["axes"], spec["hz"])

for before, event, after in vla_steps(
    api, demo_policy, instruction="pinch-if-near", steps=4, view="hand"
):
    print(event["id"], before.ref["seq"], after.ref["seq"])
    print("期望", after.frame["target"])
    print("台架实测", after.frame["world"]["measured"])
    print("全身实测", after.frame["body"]["hand"])
```

将 `demo_policy` 替换为自己的 `policy(instruction, obs)`。回调可读取 `obs.image.rgb_png`、`obs.image.depth_mm_png`、`obs.image.metadata` 与 `obs.frame`，返回一个包含 `hand`、`body` 或 `lift` 的动作字典。`vla_steps` 负责加上 `action` 外层，并在下一帧核对控制事件编号。图像是 PNG 文件字节，进入模型前按其训练时的通道顺序和标定方式解码。语言指令由外部模型消费。

`frame.axes` 是霍尔解码后的输入，`frame.target` 是控制权仲裁后的指令，`frame.world.measured` 与 `frame.body.hand` 是两个仿真世界各自的实际六轴读数。用后两者观察受力和跟踪误差。台架和全身共享控制量，接触环境独立，详见[全身模型与碰撞检查](body.md)。

## 对外接口

所有路径前缀为 `/api/v1`。读请求使用 GET，写请求使用 POST 与 `application/json`。服务仅监听本机回环。版本、轴名、关节限位和示例以当前服务的 `/spec` 为准。

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| `api.health()` 与 `api.discover()` | `/health`、`/spec` | 进程标识、时钟、场景规格与示例负载 |
| `api.observe()` | `/observe` | 当前帧、观测标识、暂停状态 |
| `api.observe("hand", depth=True)` | `/observe?view=hand&depth=1` | 从同一帧的关节坐标渲染 RGB 和深度 |
| `api.state()` | `/state` | 输入状态、占用者、近期事件、采集进度 |
| `api.act(adapter, obs, payload)` | `/act` | 送入一条有对应观测的模型输出 |
| `api.feedback(event)` | `/observe` | 读取接受事件之后的状态，核对每个相关控制域仍属于该事件 |
| `api.events(after)` | `/events?after=…` | 查询给定编号之后的事件，服务保留最近 128 条 |
| `api.sensors(…)` | `/sensors` | 接入已启用的外部观测 |
| `api.command(op, **fields)` | `/command` | 显式操作工作台，例如采集、手动模式、输入开关 |

`/observe` 的相机参数可选 `hand`、`side`、`body`、`wrist`。前两种查看独立抓取台架，后两种查看全身和右手附近。`wrist` 使用固定的外部相机，镜头不会跟随手腕。当前服务输出 448 × 336 像素、45° 垂直视场角的仿真碰撞几何图。RGB 为 8 位三通道，深度为 16 位单通道毫米值。HTTP JSON 的 `rgbPng` 与 `depthMmPng` 是 Base64，客户端已代为解码。实时状态还可通过 `/stream` WebSocket 订阅，刷新频率与控制时钟相互独立。

### 四类适配器

下表每一行都是可以单独传给 `api.act(适配器名, obs, payload)` 的 `payload`。所有数字必须有限，布尔值不能替代角度或帧号。

| 适配器 | 最小示例 | 接入方式 |
| --- | --- | --- |
| `vla` | `{"action":{"hand":[0.42,0.62,0.48,0.12,0.09,0.09]}}` | 视觉、语言、本体状态进入外部策略，返回当下的目标。 |
| `wam` | `{"action":{"lift":0.1},"prediction":{"heightMm":0,"afterMs":200}}` | 动作与未来高度一同提交。到时按事件编号对比仿真测量值。 |
| `llm` | `{"intent":"pinch","strength":0.7}` | 外部模型先输出结构化意图，服务将其映射到手部目标。 |
| `agent` | `{"task":"mark","output":{"transport":"infrared","device":"virtual.sensor","event":"mark"}}` | 任务标记附带单步 `action`、软件输出事件或两者。 |

- **共用动作结构**　`hand` 需六个 0–1 数值，顺序见 `discover()["axes"]`。`body` 是稀疏关节弧度字典，例如 `{"right_shoulder_pitch_joint":-0.27}`，未提及的关节维持原目标。`lift` 为 0–1 的桌面试验台升降比例。一次请求可组合多个域。
- **延迟预测**　WAM 的 `heightMm` 取值 −2000 至 2000，表示物体最低碰撞面离桌高度的预测值。`afterMs` 为 5–5000 的整数，按接受动作时的仿真帧向后取最近的控制步。预测只用于计算绝对误差。用 `api.prediction(event)` 等待对应事件，换轮或重置导致取消时会抛出 `Conflict`。
- **结构化意图**　`close`、`pinch`、`point` 可传 `strength`，范围 0–1，默认 1。`open` 和 `home` 只接受意图名。`home` 提交全身初始目标角，不会清空仿真时钟。
- **任务事件**　`task` 最多 160 个可见字符。`transport` 支持 `wifi` 和 `infrared`，`device` 和 `event` 各不超过 64 个可见字符。事件写入本机软件日志，没有无线发送或实体动作。

### 时序、控制权和错误处理

1. 读取一帧 `obs`，保留其 `run`、`epoch` 与 `seq`。`run` 区分服务进程，`epoch` 区分场景段，`seq` 为进程内递增仿真帧号。图像渲染与推理时间都占用观测的有效期。
2. 发送 `adapter`、`client`、`observation`、`payload` 和可选 `ttlMs`。同一 `adapter/client` 的观测号必须严格递增，同一帧不能重复提交。观测最迟须在服务记录该帧后的 2 秒内到达。过期结果应丢弃，使用新观测重新推理。
3. 服务按 `hand`、`body`、`lift` 独立分配控制权。一次动作涉及多个域时统一检查。同一拥有者可续期，其他拥有者遇到占用会收到 409。`ttlMs` 取 50–10000 的整数，默认为 1200，按本机单调时间计时。暂停仿真也会消耗有效期。
4. 读取后续帧检查 `leases` 与测量值。服务返回 `accepted` 只说明动作已获接收。到期或释放后，手部及升降回到当前输入源，全身保持最后的目标角。界面的手动操作可以接回相应控制域。示例客户端不会自动释放其他人的控制权。
5. 常规仿真以 200 Hz 更新，图像 RPC 允许跳帧。连续采集应通过记录接口完成。换物体、调整立柱、工作台复位及自动换轮都会废弃旧观测并取消未评分的预测。自动换轮后，有效的动作控制权仍按剩余时间到期。HTTP 400 表示字段或范围错误，409 表示状态冲突，404 表示记录不存在。网络中断时先查看 `events` 和 `state`，避免重复执行写操作。

## 接入用户启用的传感器

在工作台的设备页启用对应输入。下面仅发送合成姿态，不读取本机硬件。测试环境可通过 `api.command("sensor", kind="imu", enabled=True)` 显式开启这个输入。

```python
import time
from examples import Client

api = Client(client="synthetic-imu")
sample = api.sensors(
    "imu",
    "demo-unit",
    {"quaternion": [1.0, 0.0, 0.0, 0.0]},
    t_us=time.monotonic_ns() // 1000,
    frame="palm",
)
print(sample["id"])
```

同一 `kind/device` 的源时间戳 `tUs` 以微秒严格递增。服务器另记接收时刻 `arrivalUs`。`frame.observations` 包含本步收到的全部新样本，`frame.sensors` 按类型保留最近 1 秒内的最新样本。请在外部明确坐标系、标定和跨设备时钟关系，服务保留 `frame` 标签和原始数值。

| 类型 | `value` 结构 |
| --- | --- |
| `imu` | 归一化 `quaternion`，顺序 w,x,y,z，可附三轴 `gyroRad`、`accelMps2`。 |
| `gps` | `lat`、`lon`，可附 `altM`、`accuracyM`。 |
| `radar` | `points` 最多 256 点，每点 `[x,y,z,v]`。 |
| `vision` | `frameId`、`width`、`height`，可附 `caption` 和最多 128 个 `{class,xyxy,score}` 检测框。坐标归一化到 0–1。 |

## 仿真相机标定

`api.observe(view="hand", depth=True).image.metadata` 带有 `K`、`cameraToWorld`、`clipM`、`world`。像素坐标以左上像素中心为 (0, 0)，相机坐标遵循 OpenCV 的右、下、前约定。`cameraToWorld` 是行主序 4×4 齐次变换，平移单位为米。深度图为轴向距离，毫米整数，到 65,535 饱和。裁剪远面、饱和和零深度都应排除。观测层使用单一中心采样。桌面 Three.js 场景可以单独抗锯齿。

```python
import numpy as np


def unproject(u, v, depth_mm, camera):
    p = np.linalg.solve(camera["K"], [u, v, 1]) * (depth_mm / 1000)
    return (np.asarray(camera["cameraToWorld"]) @ np.r_[p, 1])[:3]
```

`body` 和 `wrist` 属于全身世界，`hand` 和 `side` 属于台架。两组世界之间没有外参关系。参见[离线提取与保存](dataset.md)。

## 采集与检索

以下示例在空闲工作台运行。开始后将自己的推理调用放入 `try` 段。记录完成写入后才会出现在列表里。使用新文件名下载，避免覆盖已有档案。

```python
import time
from examples import Client
from examples.research import demo_policy, vla_steps

api = Client(client="capture-demo")
run = api.command("record", mode="start", task="RGB-D callback check")["id"]
try:
    for _, event, after in vla_steps(api, demo_policy, instruction="open", steps=3):
        print(event["id"], after.ref)
finally:
    api.command("record", mode="stop")

deadline = time.monotonic() + 10
while not any(row["id"] == run for row in api.episodes()):
    if time.monotonic() > deadline:
        raise TimeoutError("Episode finalization timed out")
    time.sleep(0.05)
meta = api.episode(run)
if not meta["complete"]:
    raise RuntimeError(meta["error"])
rows = api.frames(run, start=0, count=10, stride=2)
seq, depth_png = api.camera_png(run, rows[0]["i"], view="wrist", depth=True)
assert rows[0]["seq"] == seq
api.download(run, run + ".zip")
```

`/episodes/{id}/frames` 的 `from` 是记录内从零开始的索引，`count` 为 1–100，`stride` 为 1–1000。`camera_png` 调用 `/camera.png` 按记录内坐标重新渲染图像。ZIP 内含 `manifest.json`、`frames.jsonl` 和 `signals.csv`。用 `manifest.framesSha256` 校验解压后的完整 JSONL 字节，包括换行。

## 复验

```powershell
python -m unittest discover -s tests -p test_examples.py -v
```

[集成测试](../tests/test_examples.py)创建独立的本机服务，使用临时目录、随机端口和 `--no-probe`。测试通过 HTTP 实际读取四个视角，执行四轮连续回调，核验动作归属、预测评分与取消、输入时间戳、重放帧号和档案哈希。场景切换测试还会连续复位 25 次检查帧号一致性，并用未占用控制域的新客户端验证旧图像被拒绝、新图像可提交。未连接外部策略模型、真实相机、无线设备或机器人。
