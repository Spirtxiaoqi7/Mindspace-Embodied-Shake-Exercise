# LinkerHand O6 right hand

The model is derived from [linker-bot/linkerhand-urdf, snapshot 075cc7d](https://github.com/linker-bot/linkerhand-urdf/tree/075cc7d42cc1e756bdcbece0fc069a0779fc5237/O6/right).
That repository supplies the [Apache 2.0 license](https://github.com/linker-bot/linkerhand-urdf/blob/075cc7d42cc1e756bdcbece0fc069a0779fc5237/LICENSE), reproduced in [LICENSE](LICENSE).
[LEGACY-NOTICE.txt](LEGACY-NOTICE.txt) preserves the MIT notice distributed with the intermediate local asset bundle. The upstream CAD license applies to the geometry below.

## Modifications in MESE Research

* The URDF keeps the original joint names, origins, axes, limits, passive couplings and inertias. Four long fingers reference the same proximal and distal index STL files. They share triangle indices, with source vertex deviations below 1 nm. The change removes six duplicate files. Whitespace was normalized and a modification comment added.
* The six retained binary STL files are byte-identical to their upstream counterparts. Both visualization and collision mesh references resolve offline.
* `*.mesh` contains simplified display geometry, with little-endian float32 XYZ vertices followed by unsigned 32-bit triangle indices. Counts are in `meshes.json`.
* `hulls.json` contains generated local convex point sets. `collision.json` contains their outward-facing triangles, compound link membership and the three analytic bench objects. Generated assets use metres.
* Rebuild from the repository root with `python -m mese.hand.prepare_assets`. See [the geometry audit](../../../docs/hand-physics.md) for reproduction and numerical limits.

## Source verification

SHA-256 digests below refer to the unmodified archived inputs. The distributed URDF was changed as described above.

```text
8f184faad699fbf771e388f109a4e8793b5cb190c33a87b2eba8491a3a37dd62  linkerhand_o6_right.urdf
f7fc8dae5d375e5a33251593c46f8b882c3a1aaafe89fa9544f0ef57d657f5de  meshes/hand_base_link.STL
f07c23647d61bbc3e1c195fd94a726fa1a7828d128100ad49176af4c2364645f  meshes/index_distal.STL
38c58f62b9911203069925c3d374703772927ffd3fa98049400fd75e66e7194a  meshes/index_proximal.STL
c3642be300b1ae3f7f5af071f5b1cfd4dec99e610e57e7bfe44a3b804886a360  meshes/thumb_distal.STL
6bb54d668aea4f71251d48dc010897e08717b0cd13f63b304357fdc36894b897  meshes/thumb_metacarpals.STL
d92665c1cf3304617674cb4bc64cb20bc42ee49238043a427c222e32b4bdfe56  meshes/thumb_metacarpals_base2.STL
```
