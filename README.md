# Swiss Alps 1:1 — Minecraft Java 26.1.2

A true 1:1 horizontal recreation of the Bernese Alps (Eiger, Mönch, Jungfrau,
Jungfraujoch, Aletsch Glacier, Lauterbrunnen, Grindelwald, Finsteraarhorn),
built entirely in GitHub Actions from swisstopo open data.

- **Target:** Minecraft Java **26.1.2** (DataVersion 4790, data pack format 101.1, Java 25)
- **Scale:** 1 block = 1 metre horizontally. Core map **50,000 × 40,000 blocks**, padded to whole regions **50,176 × 40,448**.
- **World height:** 4064 blocks (`min_y = -2032`, top `y = 2031`) via a world datapack overriding `minecraft:overworld`.
- **Vertical:** `scale` mode — 0 m = `y=-2032`, Finsteraarhorn 4274 m → `y=2031` (factor 0.95063). Set `SWISS_VERTICAL_MODE=clamp` for strict 1 m vertical with summits clipped.
- **Data:** swisstopo `ch.swisstopo.swissalti3d` 2 m DEM + `ch.swisstopo.swissimage-dop10` 2 m orthophoto (CC0 / open government data).
- **Blocks:** 20-block palette, nearest-colour classification from the orthophoto by elevation band (low / high / snow), leaves `persistent=true`. No caves, ores, structures or survival resources (scenery map, like Amon's).

## Install

1. Download `world-template.zip` and **all 130** `swiss-alps-sXX-YY.zip` slices from the latest Release.
2. Extract `world-template.zip` into `.minecraft/saves/Swiss Alps 1to1/` (folder must contain `level.dat`).
3. Extract every slice zip into the **same** folder — they add `dimensions/minecraft/overworld/region/r.rx.rz.mca`.
4. Launch Java 26.1.2 and open **Swiss Alps 1:1**.

Slices are 8×8 regions (4096×4096 blocks), 13×10 grid, 130 files. Merge by unzipping; no script needed.

## Reference

Recreation target: Amon's *Swiss Alps (Release)* — https://youtu.be/aGDslGEU7EY
(Amon's download is 132 GB with pre-rendered Distant Horizons + mods/shaders; this project is the terrain world only. Add Distant Horizons yourself for long-distance LODs.)

## How the build works

- `.github/workflows/test.yml` — builds the world template with a real 26.1.2 server, builds spawn slice `s06-04`, validates NBT, merges template + slice, boots the real server and proves the spawn chunk loads.
- `.github/workflows/build-release.yml` — manual dispatch. Builds template, creates the release, builds 130 slices in a 20-way matrix, uploads each zip to the Release, verifies 131 assets.
- `swissalps/stac.py` — STAC discovery + tile downloads (strict 1 km cell intersection).
- `swissalps/terrain.py` — 1 m DEM/RGB mosaic per slice.
- `swissalps/mapper.py` — elevation → Y, orthophoto → palette index.
- `swissalps/anvil.py` — custom Anvil/NBT writer (DataVersion 4790, 254 sections, 12-bit heightmaps, 5-bit section packing).
- `swissalps/builder.py` — slice build + zip (`dimensions/minecraft/overworld/region/...`).

## Local usage (not needed for the build)

Everything heavy runs on GitHub Actions. Local Python only needs `requirements.txt` if you want to run a slice yourself.
