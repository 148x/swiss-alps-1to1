"""Single source of truth for world geometry, data sources and block palette."""
from __future__ import annotations

import os

# --- Target save format -----------------------------------------------------
MC_VERSION = "26.1.2"
DATA_VERSION = 4790
DATA_PACK_FORMAT = (101, 1)

# --- World height (Minecraft limit: total height <= 4064, top y <= 2031) ----
MIN_Y = -2032
WORLD_HEIGHT = 4064
MAX_Y = MIN_Y + WORLD_HEIGHT - 1  # 2031
MIN_SECTION = MIN_Y // 16  # -127
MAX_SECTION = MAX_Y // 16  # 126
SECTION_COUNT = WORLD_HEIGHT // 16  # 254

# Highest point in the map area (Finsteraarhorn, 4274 m).
# Vertical mode "scale" squeezes sea level..4274 m into the 4064-block range.
# Vertical mode "clamp" keeps 1 block = 1 m and clips summits at y=2031.
SOURCE_MAX_ELEVATION_M = 4274.0
VERTICAL_MODE = os.environ.get("SWISS_VERTICAL_MODE", "scale")
if VERTICAL_MODE == "clamp":
    VERT_SCALE = 1.0
else:
    VERT_SCALE = (WORLD_HEIGHT - 1) / SOURCE_MAX_ELEVATION_M
    VERTICAL_MODE = "scale"

# --- Real-world footprint (LV95 / EPSG:2056, metres) ------------------------
# Bernese Alps: Eiger, Moench, Jungfrau, Jungfraujoch, Aletsch Glacier,
# Lauterbrunnen, Grindelwald, Finsteraarhorn. 50 km x 40 km core.
MAP_ORIGIN_E = 2_615_000
MAP_ORIGIN_N = 1_176_000  # northern edge; world +Z runs south from here
MAP_WIDTH_M = 50_000
MAP_DEPTH_M = 40_000

# Region files are 32x32 chunks = 512x512 blocks. Pad the core to whole regions.
REGION_BLOCKS = 512
WORLD_WIDTH = ((MAP_WIDTH_M + REGION_BLOCKS - 1) // REGION_BLOCKS) * REGION_BLOCKS
WORLD_DEPTH = ((MAP_DEPTH_M + REGION_BLOCKS - 1) // REGION_BLOCKS) * REGION_BLOCKS
REGIONS_X = WORLD_WIDTH // REGION_BLOCKS  # 98
REGIONS_Z = WORLD_DEPTH // REGION_BLOCKS  # 80
MAP_REGIONS_TOTAL = REGIONS_X * REGIONS_Z  # 7840

# Build slices: 8x8 regions = 4096x4096 blocks per GitHub Actions job.
SLICE_REGIONS = 8
SLICES_X = (REGIONS_X + SLICE_REGIONS - 1) // SLICE_REGIONS  # 13
SLICES_Z = (REGIONS_Z + SLICE_REGIONS - 1) // SLICE_REGIONS  # 10
SLICE_COUNT = SLICES_X * SLICES_Z  # 130

# --- swisstopo STAC ---------------------------------------------------------
STAC_BASE = "https://data.geo.admin.ch/api/stac/v0.9"
COLLECTION_DEM = "ch.swisstopo.swissalti3d"
COLLECTION_ORTHO = "ch.swisstopo.swissimage-dop10"
DEM_ASSET_SUFFIX = "_2_2056_"  # 2 m resolution
ORTHO_ASSET_SUFFIX = "_2_2056.tif"  # 2 m/px colour orthophoto
USER_AGENT = "swiss-alps-1to1/1.0 (github.com/148x/swiss-alps-1to1)"

# --- Block palette ----------------------------------------------------------
AIR = "minecraft:air"
STONE = "minecraft:stone"
DIRT = "minecraft:dirt"

# (block id, representative RGB sampled from the vanilla texture)
PALETTE: list[tuple[str, tuple[int, int, int]]] = [
    ("minecraft:grass_block", (124, 155, 78)),
    ("minecraft:moss_block", (94, 120, 62)),
    ("minecraft:podzol", (96, 68, 38)),
    ("minecraft:coarse_dirt", (119, 89, 65)),
    ("minecraft:dirt", (134, 96, 67)),
    ("minecraft:stone", (127, 127, 127)),
    ("minecraft:andesite", (136, 136, 136)),
    ("minecraft:gravel", (132, 128, 126)),
    ("minecraft:cobblestone", (122, 122, 122)),
    ("minecraft:sand", (219, 211, 160)),
    ("minecraft:clay", (160, 166, 179)),
    ("minecraft:snow_block", (240, 250, 250)),
    ("minecraft:packed_ice", (141, 180, 214)),
    ("minecraft:blue_ice", (116, 167, 224)),
    ("minecraft:water", (63, 118, 228)),
    ("minecraft:terracotta", (152, 94, 67)),
    ("minecraft:oak_leaves", (80, 110, 46)),
    ("minecraft:spruce_leaves", (56, 84, 44)),
    ("minecraft:diorite", (188, 188, 188)),
    ("minecraft:granite", (154, 106, 88)),
]

# Extra block-state properties emitted into the chunk palette.
BLOCK_PROPERTIES: dict[str, dict[str, str]] = {
    "minecraft:oak_leaves": {"persistent": "true"},
    "minecraft:spruce_leaves": {"persistent": "true"},
}

BLOCK_ID = {name: i for i, (name, _) in enumerate(PALETTE)}
PALETTE_RGB = [rgb for _, rgb in PALETTE]

# Candidate blocks by elevation band. Blocks are indices into PALETTE.
LOW_BLOCKS = [
    BLOCK_ID[b]
    for b in (
        "minecraft:grass_block",
        "minecraft:moss_block",
        "minecraft:podzol",
        "minecraft:coarse_dirt",
        "minecraft:dirt",
        "minecraft:stone",
        "minecraft:andesite",
        "minecraft:gravel",
        "minecraft:cobblestone",
        "minecraft:sand",
        "minecraft:clay",
        "minecraft:terracotta",
        "minecraft:oak_leaves",
        "minecraft:spruce_leaves",
        "minecraft:water",
    )
]
HIGH_BLOCKS = [
    BLOCK_ID[b]
    for b in (
        "minecraft:stone",
        "minecraft:andesite",
        "minecraft:diorite",
        "minecraft:granite",
        "minecraft:gravel",
        "minecraft:cobblestone",
        "minecraft:snow_block",
        "minecraft:packed_ice",
        "minecraft:blue_ice",
        "minecraft:grass_block",
        "minecraft:moss_block",
    )
]
SNOW_BLOCKS = [
    BLOCK_ID[b]
    for b in (
        "minecraft:snow_block",
        "minecraft:packed_ice",
        "minecraft:blue_ice",
        "minecraft:stone",
        "minecraft:andesite",
        "minecraft:diorite",
        "minecraft:gravel",
    )
]
# Blocks that sit on bare rock/ice get stone beneath; others get dirt.
DIRT_BLOCKS = {
    BLOCK_ID[b]
    for b in (
        "minecraft:grass_block",
        "minecraft:moss_block",
        "minecraft:podzol",
        "minecraft:coarse_dirt",
        "minecraft:dirt",
        "minecraft:sand",
        "minecraft:clay",
        "minecraft:terracotta",
        "minecraft:oak_leaves",
        "minecraft:spruce_leaves",
    )
}
WATER_ID = BLOCK_ID["minecraft:water"]

# Fixed section palette: air + every block. Order is stable so indices match.
SECTION_PALETTE = [AIR] + [name for name, _ in PALETTE]
SECTION_BLOCK_INDEX = {name: i for i, name in enumerate(SECTION_PALETTE)}
