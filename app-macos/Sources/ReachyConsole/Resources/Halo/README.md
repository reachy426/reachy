# Stage halo textures

`fog.png` is adapted from Kenney Vleugels' [Particle Pack 1.1](https://kenney.nl/assets/particle-pack), released under [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/).

Source sprites from the same [pinned CC0 mirror](https://github.com/Calinou/kenney-particle-pack/tree/ab7086639ee73be31abd87feb21bf1402d4e8144/addons/kenney_particle_pack):

| Stage asset | Source |
| --- | --- |
| `fog`, `fog-lobes`, `fog-plume` | `smoke_07`, `smoke_04`, `smoke_05` |
| `game-vortex`, `game-cut`, `game-magic` | `twirl_01`, `slash_02`, `magic_03` |
| `dust`, `leak` | `spark_03`, `flare_01` plus original masks |
| `classic`, `caustics` | Original gradient mask and ripple field |
| `vector-shards`, `vector-arcs`, `aurora`, `contours` | Original vectors in `app-macos/Art/Halo` |

The textures are white tintable alpha masks. They are softened offline; the app moves, scales, rotates and adjusts opacity without a live blur. To rebuild the new masks and SVGs from the named source PNGs, run `uv run app-macos/Scripts/bake-halo.py <sprite-folder>`. The existing `fog.png` is kept as-is.
