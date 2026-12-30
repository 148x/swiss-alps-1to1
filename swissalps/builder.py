"""Build one region-aligned slice of the Swiss Alps world and zip it."""
from __future__ import annotations

import os
import shutil
import time
import zipfile
from pathlib import Path

from . import anvil, config as C
from . import mapper, terrain

REGION_SUBDIR = Path("dimensions/minecraft/overworld/region")


def slice_name(sx: int, sz: int) -> str:
    return f"swiss-alps-s{sx:02d}-{sz:02d}"


def build_slice(
    sx: int,
    sz: int,
    work_dir: Path,
    dist_dir: Path,
    cache_dir: Path,
    log=print,
) -> Path:
    t0 = time.time()
    b = terrain.slice_bounds(sx, sz)
    name = slice_name(sx, sz)
    log(f"[{name}] block box x={b.x0}..{b.x1} z={b.z0}..{b.z1} ({b.width}x{b.depth})")
    log(f"[{name}] regions rx={b.rx0}..{b.rx1 - 1} rz={b.rz0}..{b.rz1 - 1}")
    log(f"[{name}] LV95 E={b.e0}..{b.e1} N={b.n0}..{b.n1}")

    dem, rgb = terrain.load_slice_mosaic(b, cache_dir, log=log)
    log(f"[{name}] mosaic ready in {time.time() - t0:.1f}s, elevation {dem.min():.1f}..{dem.max():.1f} m")
    y_top, surf, sub = mapper.surface_and_subsurface(dem, rgb)
    log(f"[{name}] mapped: y_top {int(y_top.min())}..{int(y_top.max())} in {time.time() - t0:.1f}s")
    del dem, rgb

    out_regions.mkdir(parents=True, exist_ok=True)

    total_chunks = 0
    total_bytes = 0
    for rz in range(b.rz0, b.rz1):
        for rx in range(b.rx0, b.rx1):
            path = out_regions / f"r.{rx}.{rz}.mca"
            chunks, size = anvil.write_region(path, rx, rz, y_top, surf, sub, b.x0, b.z0)
            total_chunks += chunks
            total_bytes += size
        log(f"[{name}] rz={rz} done, {total_bytes / 1e6:.1f} MB, {time.time() - t0:.0f}s")

    log(f"[{name}] regions built: {total_chunks} chunks, {total_bytes / 1e6:.1f} MB raw")

    dist_dir.mkdir(parents=True, exist_ok=True)
    zip_path = dist_dir / f"{name}.zip"
    tmp = zip_path.with_suffix(".zip.tmp")
    with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_STORED, allowZip64=True) as zf:
        for rz in range(b.rz0, b.rz1):
            for rx in range(b.rx0, b.rx1):
                src = out_regions / f"r.{rx}.{rz}.mca"
                zf.write(src, arcname=str(REGION_SUBDIR / src.name))
    os.replace(tmp, zip_path)
    log(f"[{name}] wrote {zip_path} ({zip_path.stat().st_size / 1e6:.1f} MB) in {time.time() - t0:.0f}s")
    shutil.rmtree(work_dir / name, ignore_errors=True)
    return zip_path
