"""Turn elevation + orthophoto into per-column surface height and block ids."""
from __future__ import annotations

import numpy as np

from . import config as C

_PAL = np.asarray(C.PALETTE_RGB, dtype=np.int16)
_LOW = np.asarray(C.LOW_BLOCKS, dtype=np.int32)
_HIGH = np.asarray(C.HIGH_BLOCKS, dtype=np.int32)
_SNOW = np.asarray(C.SNOW_BLOCKS, dtype=np.int32)

_SNOWLINE_M = 2800.0
_TREELINE_M = 2100.0
_STONE_SECTION = C.BLOCK_ID["minecraft:stone"] + 1
_DIRT_SECTION = C.BLOCK_ID["minecraft:dirt"] + 1
_DIRT_SET = np.zeros(len(C.PALETTE), dtype=bool)
for _i in C.DIRT_BLOCKS:
    _DIRT_SET[_i] = True


def _nearest(rgb: np.ndarray, candidates: np.ndarray) -> np.ndarray:
    """Nearest palette index (into C.PALETTE) among candidates for an (N,3) block."""
    cols = _PAL[candidates]  # (K,3)
    best_d = np.full(rgb.shape[0], 1 << 30, dtype=np.int32)
    best_i = np.zeros(rgb.shape[0], dtype=np.int32)
    r = rgb[:, 0].astype(np.int32)
    g = rgb[:, 1].astype(np.int32)
    b = rgb[:, 2].astype(np.int32)
    for j, ci in enumerate(candidates):
        dr = r - int(cols[j, 0])
        dg = g - int(cols[j, 1])
        db = b - int(cols[j, 2])
        d = dr * dr + dg * dg + db * db
        better = d < best_d
        best_d = np.where(better, d, best_d)
        best_i = np.where(better, ci, best_i)
    return best_i


def column_heights(dem_m: np.ndarray) -> np.ndarray:
    raw = dem_m.astype(np.float32) * C.VERT_SCALE
    y = np.rint(raw).astype(np.int32) + C.MIN_Y
    np.clip(y, C.MIN_Y + 1, C.MAX_Y, out=y)
    return y


def classify_surface(dem_m: np.ndarray, rgb: np.ndarray) -> np.ndarray:
    """Per-pixel palette index (0..len(PALETTE)-1)."""
    h, w, _ = rgb.shape
    out = np.empty((h, w), dtype=np.uint8)
    elev = dem_m.reshape(-1)
    flat_rgb = rgb.reshape(-1, 3)
    flat_out = out.reshape(-1)
    step = 1 << 19  # 512k pixels per block keeps temporaries small
    for s in range(0, flat_rgb.shape[0], step):
        e = min(s + step, flat_rgb.shape[0])
        eb = elev[s:e]
        c = flat_rgb[s:e]
        res = np.empty(e - s, dtype=np.uint8)
        low = eb < _TREELINE_M
        high = (~low) & (eb < _SNOWLINE_M)
        snow = eb >= _SNOWLINE_M
        if low.any():
            res[low] = _nearest(c[low], _LOW)
        if high.any():
            res[high] = _nearest(c[high], _HIGH)
        if snow.any():
            res[snow] = _nearest(c[snow], _SNOW)
        flat_out[s:e] = res
    return out


def surface_and_subsurface(dem_m: np.ndarray, rgb: np.ndarray):
    """Returns (y_top int32, surf_section_idx uint8, sub_section_idx uint8)."""
    y_top = column_heights(dem_m)
    surf = classify_surface(dem_m, rgb)
    # Section palette indices: air=0, blocks start at 1 in PALETTE order.
    surf_sec = (surf.astype(np.uint8) + 1).astype(np.uint8)
    sub_sec = np.where(_DIRT_SET[surf], _DIRT_SECTION, _STONE_SECTION).astype(np.uint8)
    return y_top, surf_sec, sub_sec
