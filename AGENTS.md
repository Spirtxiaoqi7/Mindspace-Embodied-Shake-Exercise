# Working on MESE Research

Start with [the architecture](docs/architecture.md), the entry point [mese/__main__.py](mese/__main__.py) and the tests for the module you will change. Keep agent context focused. The application is the research edition of Mindspace - Embodied Shake Exercise.

## Ownership

| Change | Read first | Primary test |
| --- | --- | --- |
| New action adapter, observation or arbitration | `mese/controls` and `docs/controllers.md` | `test_controls.py`, `test_examples.py` |
| Runtime or HTTP schema | `mese/runtime.py`, `mese/commands.py` and `mese/api.py` | `test_examples.py` |
| Serial, signal health, consent or fallback | `mese/hardware` and `docs/hardware.md` | `test_hybrid*.py`, `test_guidance.py` |
| Sensor response or finger coupling | `mese/glove.py`, `mese/hand/decoder.py` and `mese/hand/wearer.py` | `test_hand_physics.py` and `mese.hand.evaluate` |
| Contact physics, collision geometry or G1 mount | `docs/hand-physics.md` and `docs/body.md` | `test_hand_physics.py`, `test_body*.py` |
| Capture, RGB-D or dataset export | `docs/dataset.md`, `mese/camera.py` and `mese/capture` | `test_archive.py`, `test_rgbd.py` |
| Render, controls or responsive layout | `mese/web/core.js`, `mese/web/app.js` and the relevant feature module | `tools/interaction.py` |
| Hand geometry, connector order or assembly | `hardware/right-hand/README.md` and `docs/hand` | `python tools/verify_hand.py`, `python tools/site_check.py` |
| Desktop bundle | `docs/desktop.md` and `desktop/package.py` | `python desktop/package.py --check` and the EXE interaction run |

## Invariants

* One authoritative clock, two independent physics scenes. No browser-side dynamics, animated prop attachment or hard-coded successful outcomes. Keep conditions shared between the bench and its independent audits.
* Control packets reference an observation. Resolve domain conflicts atomically. Accept a single action, without trajectory planning. Models run outside the backend. VLA is the primary fine-grained interface.
* Physical connectors P01–P16 are one-based. The middle finger uses P07, P08 and P09 by default. Keep the port permutation distinct from logical role order. Do not mix simulated neighbours into measured peak-branch decisions.
* Preserve per-port consent, qualification and fallback. Keep real, simulated and fixture data distinguishable in recordings. Avoid local device IDs, operator files, telemetry and local paths in commits or public demos.
* Keep protocol field names, units and status semantics in sync with examples and docs. Calibrated image frames and pose data must describe the same state. Test at least one failure case for every new successful experiment.
* The app loads its own assets offline. Preserve model provenance and distribution notices. Regenerate binary assets only via their build scripts. Keep user records outside the source tree.
* UI changes need real clicks and recorded visual verification. Use an isolated `--no-probe` server or the desktop QA mode. Store temporary evidence in `.work/`. Document exactly which tests ran and separate synthetic results from physical observations.

## Routine checks

```powershell
python -m pip install -r requirements-dev.txt
python -m ruff check .
python -m ruff format --check .
python -m unittest discover -s tests -v
python tools/interaction.py --out .work/ui
```

The local Windows browser test uses installed Edge. On Linux install a Playwright Chromium browser and provide Mesa/OpenGL. The interactive test can target `--desktop dist/MESE.exe` on Windows. Do not stage build trees, machine-generated local databases or serial recordings.
