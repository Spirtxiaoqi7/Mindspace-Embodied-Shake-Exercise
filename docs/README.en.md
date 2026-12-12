<p align="center">
 <a href="https://spirtxiaoqi7.github.io/Mindspace-Embodied-Shake-Exercise/"><img width="100%" src="assets/mese-cover.png" alt="MESE concept illustration inspired by Mindspace"></a>
</p>

<h1 align="center">Mindspace - Embodied Shake Exercise</h1>
<p align="center"><strong>Think. Make contact. Act.</strong></p>
<p align="center">MESE explores how a language model can use a body to perceive the world, act in it, and reconsider its next move in light of what actually happened.</p>

<p align="center">
<a href="https://spirtxiaoqi7.github.io/Mindspace-Embodied-Shake-Exercise/"><strong>Explore the project</strong></a> ·
<a href="https://spirtxiaoqi7.github.io/Mindspace-Embodied-Shake-Exercise/#body">Whole-body experiment</a> ·
<a href="https://spirtxiaoqi7.github.io/Mindspace-Embodied-Shake-Exercise/hand/">Glove drawings</a> ·
<a href="https://github.com/Spirtxiaoqi7/Mindspace-Embodied-Shake-Exercise/releases/download/v0.2.0/MESE.exe">Windows research edition</a> ·
<a href="../README.md">中文</a>
</p>

## When a model says “I touched it”, what is its evidence?

A camera sees a cup. The fingers close. They might be holding it, brushing its rim, or closing on empty air. Deciding whether to lift the arm, change the grip or look again depends on the physical consequences of the last action.

[Mindspace](https://github.com/Spirtxiaoqi7/Mindspace) studies continuity across interactions. MESE extends that question to the physical world. Can contact, resistance, slip and release become part of the context a language model uses to decide what to do next?

## One small change to the whole body

[![One G1 simulation state, viewed at two scales. The index and middle fingers contact a post.](assets/body-touch.png)](https://spirtxiaoqi7.github.io/Mindspace-Embodied-Shake-Exercise/#body)

Keep every finger target constant. Change only the right shoulder pitch target from −0.20 rad to −0.27 rad. In this simulation, two fingers now touch a post. Restore the original shoulder target and both contacts disappear. The finger commands alone are identical across all three observations.

[Compare the three states](https://spirtxiaoqi7.github.io/Mindspace-Embodied-Shake-Exercise/#body) · [Raw measurements](assets/body-contact.json) · [Reproduce the experiment](../tools/build_contact.py)

This comparison uses explicit joint targets. Our longer-term goal is to let language and vision-action models interpret the evidence and coordinate the whole body. Today's research edition runs a fixed-pelvis G1 with 29 actuated body joints and an articulated six-axis O6 on the right wrist. An independent desktop bench studies grasping and release. Their hand targets are shared, their physical states are separate.

## Phase I · A wearable instrument for studying action

A wearable glove records the intent to close a hand. A robotic hand in simulation encounters an object. These two mechanisms have different joints and can produce different outcomes, even when driven by the same signal.

[![Explorable assembly of the R7.3 right-hand glove](hand/assembly.webp)](https://spirtxiaoqi7.github.io/Mindspace-Embodied-Shake-Exercise/hand/)

| Build the instrument | Resources |
| --- | --- |
| Understand the assembly | [Interactive exploded view](https://spirtxiaoqi7.github.io/Mindspace-Embodied-Shake-Exercise/hand/) · [26-page drawing set](hand/MESE-R73.pdf) · [Bill of materials](../hardware/right-hand/) |
| Fabricate the parts | [3MF plate](../hardware/right-hand/MESE-R73.3mf) · [50 STLs](../hardware/right-hand/parts/) · [Dimensions](../hardware/right-hand/parts.csv) |
| Route each signal | [Port map](../hardware/right-hand/ports.csv) · [R1 schematic](hand/R1-schematic.pdf) · [KiCad & fabrication files](../hardware/right-hand/carrier/) · [4067 wiring](hand/M96.png) |
| Read and calibrate | [Optional XIAO firmware](../hardware/right-hand/firmware/hall16_c3/) · [Calibration](hardware.md) · [Complete hardware download](https://github.com/Spirtxiaoqi7/Mindspace-Embodied-Shake-Exercise/releases/download/v0.2.0/MESE-right-hand.zip) |

**What happens after a magnetic peak?** P07 measures middle-finger lateral motion. P08 and P09 jointly estimate flexion, mapped to one O6 actuator. In the example below, P09 falls from 1303 to 1065 as the wearer keeps closing. A monotonic reference on the same finger and the preceding samples help disambiguate the two possible poses. When the can obstructs the fingers, the measured closure lags behind the command.

| Calibrated test input | Physical response in simulation |
| :---: | :---: |
| [![Sensor calibration in the desktop app](assets/following.png)](hardware.md) | [![Can grasp on the O6 bench](assets/grasp.png)](https://spirtxiaoqi7.github.io/Mindspace-Embodied-Shake-Exercise/#trace) |

[Inspect the 8.3-second recording](https://spirtxiaoqi7.github.io/Mindspace-Embodied-Shake-Exercise/#trace) · [Download all 1,660 synthetic samples](https://github.com/Spirtxiaoqi7/Mindspace-Embodied-Shake-Exercise/releases/download/v0.2.0/MESE-synthetic.zip) · [Performance and failure cases](hand-physics.md)

## A control loop for model research

MESE gives an external model a timestamped observation. The model submits one action. A subsequent observation exposes the effects. Researchers can compare predictions with physical feedback and save an episode for later study.

- **VLA** is the primary fine-grained interface for visual observations, instructions and joint or hand targets.
- **LLM** adapters submit structured gesture intents. Broader whole-body reasoning is a research direction.
- **WAM** adapters pair an action with a prediction. The current example scores future object height.
- **Agents** use tools to observe and act. The runtime resolves competing requests for the same control domain.

[Controller contracts](controllers.md) · [Python client](../examples/client.py) · [Sample policies](../examples/research.py) · [Recording and RGB-D export](dataset.md)

## Research first

Our next questions concern coordination between arms, torso and mobility, and how to incorporate observations from real devices that people choose to connect. The research edition currently provides simulation, a read-only serial glove input and model interfaces. It ships without model weights or physical robot drivers. An application edition for everyday interaction is planned separately.

[Windows x64 download](https://github.com/Spirtxiaoqi7/Mindspace-Embodied-Shake-Exercise/releases/download/v0.2.0/MESE.exe) · [Walkthrough](https://github.com/Spirtxiaoqi7/Mindspace-Embodied-Shake-Exercise/releases/download/v0.2.0/MESE-walkthrough.mp4) · [Releases](https://github.com/Spirtxiaoqi7/Mindspace-Embodied-Shake-Exercise/releases/latest)

Open `MESE.exe` to start both the interface and the local service. Click the MESE wordmark to create the desktop launcher. The workbench starts still. For a hardware-free session, select a test device. For a real glove, consent and calibration are applied per port. Unavailable inputs can remain simulated.

For a source installation, use Python 3.13 and run the following from the repository root.

```shell
python -m pip install -r requirements.txt
python -m mese --port 8848 --no-probe
```

Open [localhost](http://127.0.0.1:8848/). Remove `--no-probe` to enable discovery of compatible serial devices. In another terminal, try `python -m examples.research manual` followed by `python -m examples.research vla --steps 4`. The sample uses a local callback.

The interface and detailed lab guides are in Chinese. Reproducible failure cases and new observation or body adapters are welcome.

[Desktop setup](desktop.md) · [Research methods](validation.md) · [Architecture](architecture.md) · [Contributing](../AGENTS.md) · [Third-party notices](../THIRD_PARTY_NOTICES.md)
