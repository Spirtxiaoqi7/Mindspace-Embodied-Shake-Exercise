# Assets and third-party notices

## Models

| Asset | Original distribution | Included notices and changes |
| --- | --- | --- |
| Unitree G1, 29-DoF rev 1.0 | [MuJoCo Menagerie, 526cc497](https://github.com/google-deepmind/mujoco_menagerie/tree/526cc497b73413ecd990200b926be9357c6e6b26/unitree_g1) | [BSD-3-Clause](mese/body/assets/LICENSE). Local decimation and collision hulls, fixed pelvis, right wrist attachment and contact fixture. [Details](docs/body.md). |
| Independent wrist inertia | [Unitree ROS, 382cc78c](https://github.com/unitreerobotics/unitree_ros/blob/382cc78ce359d789ed26c7ecdc29b638d9fcd776/robots/g1_description/g1_29dof_rev_1_0.urdf) | [BSD-3-Clause](mese/body/assets/LICENSE.unitree_ros). Replaces the combined wrist and stock rubber hand inertia. |
| LinkerHand O6 right | [linkerhand-urdf, 075cc7d4](https://github.com/linker-bot/linkerhand-urdf/tree/075cc7d42cc1e756bdcbece0fc069a0779fc5237/O6/right) | [Apache 2.0](mese/hand/model/LICENSE) and [preserved intermediate notice](mese/hand/model/LEGACY-NOTICE.txt). [Modifications, provenance and digests](mese/hand/model/README.md). |

## Glove and carrier

The R7.3 right-hand instrument follows the linkage concept in [nepyope / Project Homunculus](https://github.com/nepyope/Project-Homunculus/tree/d5a86a13dff502381de2f3703d1badd637ca201c/glove). The [hardware guide](hardware/right-hand/) identifies the mechanical changes and the separate R1 board. The [upstream KiCad notice](hardware/right-hand/carrier/UPSTREAM-LICENSE.txt) concerns the Homunculus PCB reference. Do not apply a PCB notice to all of the mechanical, software or artwork files. The documentation viewer includes its [Three.js license](docs/hand/vendor/LICENSE.txt).

## Software

* [Three.js r164](https://github.com/mrdoob/three.js/tree/r164) and OrbitControls are distributed locally under the [MIT license](mese/hand/web/vendor/LICENSE.txt).
* [MuJoCo](https://github.com/google-deepmind/mujoco), [NumPy](https://numpy.org/), [aiohttp](https://github.com/aio-libs/aiohttp) and [pySerial](https://github.com/pyserial/pyserial) provide the simulation, array, transport and serial runtimes. See [runtime versions](requirements.txt) and the [Windows dependency lock](desktop/requirements.lock).
* The Windows distribution bundles [CPython](https://www.python.org/), the .NET runtime and the [WebView2 SDK](https://www.nuget.org/packages/Microsoft.Web.WebView2). It uses the installed WebView2 Evergreen runtime. The [build script](desktop/package.py) retains Python distribution metadata, runtime license files and desktop notices inside the local application package.
* Playwright, Node, FFmpeg and geometric audit tools are development dependencies. They are not required to launch the desktop application.

## Artwork

[MESE Research cover and generation notes](docs/assets/illustration.md) reference the [Mindspace](https://github.com/Spirtxiaoqi7/Mindspace) companion illustration. It is concept artwork. The project screenshots and research videos show application output. The original brands, model names and design marks remain with their respective owners.

Third-party notices apply to their respective components. This file does not grant a license to unrelated source code, artwork or model weights.
