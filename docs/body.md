# G1 全身试验台与 O6 右手

科研版把全身和桌面抓取分成两个 MuJoCo 世界。它们共享六轴输入、右手 URDF、主动关节和被动耦合。全身世界的腕、掌、指尖都位于同一棵运动学树上，手会受到重力、身体和立柱的约束。桌面世界独立验证物体能否被抓起、保持、放下。两处的接触力和物体位置不能相互套用。

## 从一个可复现实验开始

在项目根目录执行以下代码。脚下两组接触会始终出现在站姿快照中，检查立柱时仅筛选含 `fixture` 的接触。

```python
from mese.body import BodyWorld

b = BodyWorld()
b.fixture(True)  # 右手前方，半径 45 mm
b.step(0.6, [0.0] * 6)  # 手掌张开
b.apply({"right_shoulder_pitch_joint": -0.27})
b.step(0.6, [0.0] * 6)
print([c for c in b.snapshot()["contacts"] if "fixture" in (c["a"], c["b"])])
b.apply({"right_shoulder_pitch_joint": -0.20})
b.step(0.6, [0.0] * 6)
```

参考运行时，触碰阶段出现 `rh_index_distal` 和 `rh_middle_distal`，恢复右肩初始角度后两处接触解除。若使用持续变化的真实手指输入，接触组合也会变化。

### 对照肩部指令与接触

![同一全身状态下的 G1 与 O6 指尖](assets/body-touch.png)

在手部目标始终为零的条件下，三次采样的右肩俯仰目标分别为 −0.20、−0.27、−0.20 rad。只改变这一处关节，O6 和立柱的接触对数依次为 0、2、0。中间一帧的仿真关节角为 −0.246874 rad。两对接触由模型中的食指和中指末节产生，每对含两个接触点。表中力的单位为 N，是模型在该瞬间的结果。

[对照三个状态](https://spirtxiaoqi7.github.io/Mindspace-Embodied-Shake-Exercise/#body) · [逐帧数据](assets/body-contact.json) · [重建脚本](../tools/build_contact.py)

安装开发依赖后运行 `python -m tools.build_contact`。Windows 需要 Edge，其他系统使用 Playwright Chromium。脚本保持全身模型的固定骨盆，在同一帧摆放两个视角。右图是外部正交特写，便于阅读接触位置。模型控制接口使用的 RGB-D 相机另有[成像参数](controllers.md)。肩部对照实验直接指定测试角度，未运行语言模型。

## 控制约定

| 接口 | 语义 |
| --- | --- |
| `spec()` | 29 个关节的名称、中文标签、范围、初始角、分组和连杆下标。世界坐标为米，+X 向前，+Y 向左，+Z 向上。 |
| `apply({name: rad})` | 直接提交弧度目标。未列出的关节维持上一目标。未知名称、越界角度和非有限数会使整条指令失效。 |
| `step(dt, axes)` | 推进 `dt` 秒，物理解算步长 1.25 ms，不足一步的时间结转。六个 0–1 输入依次为拇指屈伸、拇指摆动、食指、中指、无名指、小指。 |
| `snapshot()` | `q` 和 `target` 按 `spec.joints` 排序，分别表示实际角与目标角。`hand` 为六轴实际角除以对应上限。`poses[i]` 对应 `spec.links[i]`，依次为 `x,y,z,qw,qx,qy,qz`。 |
| `fixture(enabled, x, y, height)` | 立柱底面中心在地面。默认关闭，初值为 (0.475, −0.23) m、高 0.84 m。X 可选 0.20–0.80 m，Y 可选 −0.60–0.60 m，高度 0.25–1.40 m。 |
| `reset()` | 重置姿态、时钟及伺服状态，保留已经布置的立柱。 |

右手六轴输入按与桌面试验相同的速度限制驱动六个电机，另有五个被动关节。左手保留厂家静态手模。骨盆固定在离地约 0.7923 m 处，重力为 9.81 m/s²。设备连接、策略推理和控制权选择都在此模块之外。模型不含步态、平衡策略、轨迹规划或真机指令发送。

`contacts` 按连杆对合并，包含两端名称 `a` 与 `b`、有效接触点数 `points`、最深穿入量 `depth_mm` 及各接触点法向力之和 `force_n`。拇指与其他指尖间有 0.2 mm 数值接触层，额外返回 `gap_mm` 和 `margin_mm`。有法向力时仍可能保留微小正间距。这个接触层不加到立柱或地面上。

立柱采用独立运动学刚体。柱顶位置由每个实例自己的 `MjData` 驱动，露出地面的圆柱与 Three.js 视图等高等径。直接在肢体内部生成立柱会导致非物理瞬时冲量，因此调整位置前会测量当前姿态与复位姿态。若初始重叠超过 1 mm，保留上一个位置并返回原因。之后由关节运动引起的接触正常交给求解器。`restore_fixture()` 仅用于重现已记录的帧。

## 验证结果与边界

```shell
python -m unittest discover -s tests -p "test_body*.py" -v
python -m mese.body.audit --write
```

安装 Node.js 时还会自动测试 Three.js 中的 42 个连杆位姿、指尖与肩部高亮、立柱尺寸和 GPU 资源释放事件。此项检查通过场景树完成，无需浏览器或网络连接。

[CPU 结果文件](../evidence/body_validation.json)包含模型哈希、接触、腕掌安装、可视外形及极值测试。以下数字来自 MuJoCo 3.17.0 的离线运行。

| 项目 | 参考结果 |
| --- | --- |
| 全身模型 | G1 29 个自由度加右手 11 个自由度，共 35 个主动控制量，42 个可见连杆。 |
| 几何对应 | 34 片 G1 原始表面共 349,418 个三角面，逐片对比 70 个方向的外轮廓投影，最大差小于 0.001 mm。该方法不能发现凸壳填平凹槽产生的偏差。 |
| 腕掌安装 | 挂点相对右腕为 (41.51, −3, 0) mm，腕与掌碰撞凸壳最近距离约 0.010 mm。腕部旋转时仍保持刚性连接。 |
| 指尖触柱 | 按上例直接改变右肩目标，两个指尖可视三角面与接触深度的差均小于 0.001 mm。只衡量本次数字模型内部一致性。 |
| 肩部自碰撞 | 右肩侧摆目标 0.30 rad，躯干阻挡后实测约 0.058 rad，抬离后接触解除。 |
| 关节极值 | 分别向每个关节提交上下限，58 次独立试验，每次保持 0.6 s，200 Hz 采样。全部状态有限，求解器警告为零。最大瞬时自穿入约 1.61 mm，地面穿入约 1.10 mm。 |

仿真的接触存在有限柔顺性。单关节到达机械限位的请求可能被躯干、其他肢体或地面阻挡。极值测试覆盖数值稳定性，未穷举多关节组合。每个 G1 部件使用原表面生成的凸壳。踝部铰架、固定骨盆与髋轴、腰部嵌套壳体之间有局部碰撞排除，详见 [model.py](../mese/body/model.py)。头部光学组件只供显示。厂商资料中的 [O6 整机质量为 360 g](https://www.linkerhand.com/details/LinkerHandO6/)，当前 URDF 的连杆合计约 114 g。模型沿用 URDF 数据。接触力、驱动速度与载荷须经实物标定后才可用于硬件估计。

## 来源与维护

- [MuJoCo Menagerie 的 Unitree G1 29-DoF rev 1.0](https://github.com/google-deepmind/mujoco_menagerie/tree/526cc497b73413ecd990200b926be9357c6e6b26/unitree_g1)提供关节、惯性和三角面。随附 [BSD-3-Clause 许可](../mese/body/assets/LICENSE)。保留源 XML，运行时由 [model.py](../mese/body/model.py) 换入本地凸壳并挂接 O6。
- [Unitree 独立 URDF](https://github.com/unitreerobotics/unitree_ros/blob/382cc78ce359d789ed26c7ecdc29b638d9fcd776/robots/g1_description/g1_29dof_rev_1_0.urdf)提供右腕独立惯性。原 XML 已计入 170 g 右手橡胶件，换手时使用 84.57647 g 的腕部惯性，避免重复计重。随附 [BSD-3-Clause 许可](../mese/body/assets/LICENSE.unitree_ros)。
- 右手共用 [O6 模型](../mese/hand/model/)及其[许可](../mese/hand/model/LICENSE)。旋转沿用试验台腕部安装方向，平移按法兰中心及掌底界面校正。真实法兰和线缆尚未测量。
- [world.py](../mese/body/world.py) 处理控制与快照，[view.js](../mese/body/view.js) 只按快照渲染，[audit.py](../mese/body/audit.py) 负责独立数值检查。设置关节阻尼以降低大幅阶跃导致的冲击，保留原始力矩限幅。前端无需自行推导运动学。
- 运行时离线使用预构建资源。需重新生成时，在开发环境安装 `trimesh`、`scipy` 后运行 `python -m mese.body.build_assets`，它会从固定版本获取原始网格并核对 SHA-256。更改外形、挂点或接触参数后需重新运行上述两条验收命令。
