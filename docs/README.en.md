[中文](../README.md) · [Interactive replay](https://spirtxiaoqi7.github.io/Mindspace-Embodied-Shake-Exercise/#trace) · [Windows program](https://github.com/Spirtxiaoqi7/Mindspace-Embodied-Shake-Exercise/releases/download/v0.1.0/MESE.exe) · [Walkthrough](https://github.com/Spirtxiaoqi7/Mindspace-Embodied-Shake-Exercise/releases/download/v0.1.0/MESE-walkthrough.mp4) · [Sample episode](https://github.com/Spirtxiaoqi7/Mindspace-Embodied-Shake-Exercise/releases/download/v0.1.0/MESE-synthetic.zip)

![MESE concept art](assets/mese-cover.png)

# Mindspace - Embodied Shake Exercise

**MESE Research v0.1.0** connects external models and human demonstrations to a local physics experiment. An observation contains an image, proprioception and contact measurements. A model submits one action against that observation. The next frame shows what happened.

The research edition inherits [Mindspace](https://github.com/Spirtxiaoqi7/Mindspace)'s local desktop architecture. Its focus is observable, repeatable experiments. A separate application edition for everyday device interaction is planned. The user interface and detailed lab guides are currently in Chinese.

## What runs today

- A fixed-pelvis Unitree G1 with 29 actuated body joints and an articulated six-axis right LinkerHand O6. Check a wrist mount, a joint limit or a contact with a test fixture.
- An independent O6 grasp bench. A can, box or ball can slip, topple and fall under contact forces. The bench and full body receive the same six hand targets. Each solves its own dynamics. The bench uses a lift fixture.
- A 16-channel Hall glove source with editable synthetic signals, read-only USB ingestion, calibration and per-port fallback. P07 senses middle-finger lateral motion. P08 and P09 jointly inform estimated flexion across three joints. The O6 middle finger has a single flexion actuator.
- External VLA, World Action Model, language-model and agent adapter contracts. A controller submits single-step actions. Domain ownership, freshness and replay checks are enforced at the local API. Example callbacks require no model weights.
- Local recording, indexed replay and ZIP export. RGB-D views are reconstructed from saved physics states. Actual device packets are stored separately from resampled control inputs. The published sample is synthetic.

![A recorded O6 bench grasp](assets/grasp.png)

## First run

Windows x64 users can run [MESE.exe](https://github.com/Spirtxiaoqi7/Mindspace-Embodied-Shake-Exercise/releases/download/v0.1.0/MESE.exe) with the [WebView2 Evergreen runtime](https://developer.microsoft.com/microsoft-edge/webview2/#download). No Python installation is needed for the desktop package. Check [SHA256SUMS.txt](https://github.com/Spirtxiaoqi7/Mindspace-Embodied-Shake-Exercise/releases/download/v0.1.0/SHA256SUMS.txt) before comparing builds.

To run from source with CPython 3.13 and an OpenGL context, install the runtime in a fresh virtual environment. Run these commands at the repository root.

```sh
python -m pip install -r requirements.txt
python -m mese --port 8848 --no-probe
```

Open [the local lab](http://127.0.0.1:8848/). In a second terminal exercise the observation and action loop.

```sh
python -m examples.research discover
python -m examples.research manual
python -m examples.research vla --steps 4
```

Use `python -m examples.research --desktop discover` to talk to a running Windows desktop session. The [example client](../examples/client.py) uses the Python standard library. The [adapter guide](controllers.md) lists units, timeouts, observation IDs, conflict responses and actions. External policies own inference. The distribution contains no trained weights or real robot actuator driver.

To derive a small RGB-D sample offline, put [the sample episode](https://github.com/Spirtxiaoqi7/Mindspace-Embodied-Shake-Exercise/releases/download/v0.1.0/MESE-synthetic.zip) in the repository root, then run

```sh
python -m examples.dataset MESE-synthetic.zip .work/rgbd --views hand side body wrist --stride 20 --limit 12
```

## What the tests show

In the [published replay](https://spirtxiaoqi7.github.io/Mindspace-Embodied-Shake-Exercise/#trace), P09 falls from 1303 to 1065 between 1.535 and 2.400 s. At the same time P08 rises from 1382 to 1637. The middle-finger command moves from 49.51% to 98.73% closed. The simulated finger reaches only 56.52% because the can blocks further closure. At 3.800 s the can is 64.8 mm above the table.

| Experiment | Observation |
| --- | --- |
| [120 synthetic episodes](../evidence/hand-regression.json) | All 60 nominal and 60 small-perturbation cases met the stated placement criteria. |
| [Lateral offset](../evidence/hand-contact.json) | With a 16 mm offset and direct six-axis commands, one of three objects was placed stably. None met the stricter placement criterion. |
| [Sensor skew](../evidence/hand-skew.json) | Of 1,024 synthetic cases, ten had mean absolute error above five percentage points. The worst individual frame missed by 33.19 points. |
| [Geometry](../evidence/hand-render.json) | Over 249 sampled frames, the largest reported contact-midpoint distance to a visible hand surface was 1.165 mm. |
| [G1 limits](../evidence/body_validation.json) | All 58 individual limit cases remained finite. Peak transient self-penetration was about 1.61 mm. |

These figures apply to the specified simulation, solver, actuator and input assumptions. They do not measure physical robot task success. URDF mass differs from the published O6 assembly mass. The full body is fixed at the pelvis and does not walk.

[Reproduction and limitations](validation.md) · [Dataset](dataset.md) · [Model provenance](../THIRD_PARTY_NOTICES.md) · [Contributor map](../AGENTS.md)
