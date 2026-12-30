"""Build a 1 m DEM + orthophoto mosaic for one region-aligned build slice."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import rasterio

from . import config as C
from . import stac


@dataclass(frozen=True)
class SliceBounds:
    sx: int
    sz: int
    rx0: int
    rx1: int
    rz0: int
    rz1: int
    x0: int
    x1: int
    z0: int
    z1: int

    @property
    def width(self) -> int:
        return self.x1 - self.x0

    @property
    def depth(self) -> int:
        return self.z1 - self.z0

    @property
    def e0(self) -> int:
        return C.MAP_ORIGIN_E + self.x0

    @property
    def e1(self) -> int:
        return C.MAP_ORIGIN_E + self.x1

    @property
    def n1(self) -> int:
        return C.MAP_ORIGIN_N - self.z0

    @property
    def n0(self) -> int:
        return C.MAP_ORIGIN_N - self.z1


def slice_bounds(sx: int, sz: int) -> SliceBounds:
    if not (0 <= sx < C.SLICES_X and 0 <= sz < C.SLICES_Z):
        raise ValueError(f"slice ({sx},{sz}) out of range")
    rx0 = sx * C.SLICE_REGIONS
    rz0 = sz * C.SLICE_REGIONS
    rx1 = min(rx0 + C.SLICE_REGIONS, C.REGIONS_X)
    rz1 = min(rz0 + C.SLICE_REGIONS, C.REGIONS_Z)
    return SliceBounds(
        sx=sx,
        sz=sz,
        rx0=rx0,
        rx1=rx1,
        rz0=rz0,
        rz1=rz1,
        x0=rx0 * C.REGION_BLOCKS,
        x1=rx1 * C.REGION_BLOCKS,
        z0=rz0 * C.REGION_BLOCKS,
        z1=rz1 * C.REGION_BLOCKS,
    )


def _read_rgb(path: Path) -> np.ndarray:
    with rasterio.open(path) as src:
        bands = min(src.count, 3)
        data = src.read(list(range(1, bands + 1)), out_shape=(bands, 500, 500))
    if bands < 3:  # grey ortho fallback
        data = np.repeat(data[:1], 3, axis=0)
    return np.transpose(data, (1, 2, 0)).astype(np.uint8)


def _read_dem(path: Path) -> np.ndarray:
    with rasterio.open(path) as src:
        return src.read(1, out_shape=(500, 500)).astype(np.float32)


def _paste(
    dst_dem: np.ndarray,
    dst_rgb: np.ndarray,
    src_dem: np.ndarray,
    src_rgb: np.ndarray,
    tile: stac.Tile,
    b: SliceBounds,
) -> None:
    tile_e0 = tile.e_km * 1000
    tile_n1 = (tile.n_km + 1) * 1000

    # Horizontal: tile spans 1000 m -> 1000 columns, 2 m pixels -> 500 source cols.
    lx0 = tile_e0 - b.e0
    dx0 = max(0, lx0)
    dx1 = min(b.width, lx0 + 1000)
    if dx1 <= dx0:
        return
    cn = (np.arange(dx0, dx1) - lx0) // 2

    # Vertical: destination row 0 is north (N = b.n1 - 0.5); tile top is tile_n1.
    lr0 = tile_n1 - b.n1  # destination row where source row would be 0
    dr0 = max(0, lr0)
    dr1 = min(b.depth, lr0 + 1000)
    if dr1 <= dr0:
        return
    rn = (np.arange(dr0, dr1) - lr0) // 2

    if rn.size == 0 or cn.size == 0:
        return
    block = dst_dem[dr0:dr1, dx0:dx1]
    block[...] = src_dem[np.ix_(rn, cn)]
    rb = dst_rgb[dr0:dr1, dx0:dx1, :]
    rb[...] = src_rgb[np.ix_(rn, cn), :]


def load_slice_mosaic(b: SliceBounds, cache_dir: Path, log=print):
    """Download needed 1 km tiles and return (elevation_m, rgb) at 1 m/px."""
    tiles_dem = stac.discover_tiles(C.COLLECTION_DEM, b.e0, b.n0, b.e1, b.n1)
    tiles_ortho = stac.discover_tiles(C.COLLECTION_ORTHO, b.e0, b.n0, b.e1, b.n1)
    log(f"tiles: DEM={len(tiles_dem)} ortho={len(tiles_ortho)}")

    want_e = set(range(b.e0 // 1000, (b.e1 - 1) // 1000 + 1))
    want_n = set(range(b.n0 // 1000, (b.n1 - 1) // 1000 + 1))
    got_dem = {(t.e_km, t.n_km) for t in tiles_dem}
    got_ortho = {(t.e_km, t.n_km) for t in tiles_ortho}
    missing_dem = [(e, n) for e in want_e for n in want_n if (e, n) not in got_dem]
    missing_ortho = [(e, n) for e in want_e for n in want_n if (e, n) not in got_ortho]
    if missing_dem:
        raise RuntimeError(f"swissALTI3D missing tiles: {missing_dem[:10]}")
    if missing_ortho:
        raise RuntimeError(f"swissIMAGE missing tiles: {missing_ortho[:10]}")

    dem_paths = stac.download_tiles(tiles_dem, cache_dir)
    ortho_paths = stac.download_tiles(tiles_ortho, cache_dir)

    dem = np.full((b.depth, b.width), np.nan, dtype=np.float32)
    rgb = np.zeros((b.depth, b.width, 3), dtype=np.uint8)
    by_key_dem = {t.tile_key: t for t in tiles_dem}
    by_key_ortho = {t.tile_key: t for t in tiles_ortho}
    for key, tile in by_key_dem.items():
        ortho_tile = by_key_ortho.get(key)
        if ortho_tile is None:
            continue
        _paste(dem, rgb, _read_dem(dem_paths[key]), _read_rgb(ortho_paths[key]), tile, b)

    if np.isnan(dem).any():
        raise RuntimeError(f"DEM mosaic has {int(np.isnan(dem).sum())} empty pixels")
    return dem, rgb
