"""swisstopo STAC discovery and tile download (1 km x 1 km COGs)."""
from __future__ import annotations

import concurrent.futures as cf
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path

import requests
from pyproj import Transformer

from . import config as C

_session = requests.Session()
_session.headers.update({"User-Agent": C.USER_AGENT})
_to_wgs84 = Transformer.from_crs("EPSG:2056", "EPSG:4326", always_xy=True)

_TILE_RE = re.compile(r"_(\d{4})-(\d{4})$")


@dataclass(frozen=True)
class Tile:
    collection: str
    tile_key: str  # "2643-1157"
    e_km: int
    n_km: int
    item_id: str
    asset_name: str
    href: str


def _bbox_wgs84(e0: float, n0: float, e1: float, n1: float) -> str:
    lons, lats = [], []
    for e, n in ((e0, n0), (e0, n1), (e1, n0), (e1, n1)):
        lon, lat = _to_wgs84.transform(e, n)
        lons.append(lon)
        lats.append(lat)
    return f"{min(lons):.6f},{min(lats):.6f},{max(lons):.6f},{max(lats):.6f}"


def _pick_asset(item: dict, collection: str) -> str | None:
    assets = item.get("assets", {})
    candidates = []
    for name, meta in assets.items():
        if not name.endswith(".tif"):
            continue
        if collection == C.COLLECTION_DEM:
            if C.DEM_ASSET_SUFFIX in name:
                candidates.append((name, meta.get("href")))
        else:
            if name.endswith(C.ORTHO_ASSET_SUFFIX) or C.ORTHO_ASSET_SUFFIX in name:
                candidates.append((name, meta.get("href")))
    if not candidates:
        return None
    # Prefer the canonical shortest key, then lexicographic order.
    candidates.sort(key=lambda t: (len(t[0]), t[0]))
    return candidates[0][1]


def discover_tiles(
    collection: str, e_min: float, n_min: float, e_max: float, n_max: float
) -> list[Tile]:
    """Return one tile per 1 km grid cell, newest item wins, covering the box."""
    bbox = _bbox_wgs84(e_min, n_min, e_max, n_max)
    url = f"{C.STAC_BASE}/collections/{collection}/items"
    params = {"bbox": bbox, "limit": 1000}
    items: list[dict] = []
    while url:
        for attempt in range(5):
            try:
                r = _session.get(url, params=params, timeout=60)
                r.raise_for_status()
                data = r.json()
                break
            except Exception:
                if attempt == 4:
                    raise
                time.sleep(2**attempt)
        items.extend(data.get("features", []))
        nxt = next((l["href"] for l in data.get("links", []) if l.get("rel") == "next"), None)
        url, params = nxt, None

    best: dict[str, tuple[str, Tile]] = {}
    for item in items:
        item_id = item.get("id", "")
        m = _TILE_RE.search(item_id)
        if not m:
            continue
        e_km, n_km = int(m.group(1)), int(m.group(2))
        # Keep only tiles whose 1 km cell truly intersects the requested box.
        te0, tn0 = e_km * 1000, n_km * 1000
        if not (te0 < e_max and te0 + 1000 > e_min and tn0 < n_max and tn0 + 1000 > n_min):
            continue
        href = _pick_asset(item, collection)
        if not href:
            continue
        tile_key = f"{e_km:04d}-{n_km:04d}"
        stamp = item.get("properties", {}).get("updated") or item.get("properties", {}).get("datetime") or ""
        tile = Tile(collection, tile_key, e_km, n_km, item_id, href.rsplit("/", 1)[-1], href)
        if tile_key not in best or stamp > best[tile_key][0]:
            best[tile_key] = (stamp, tile)
    return sorted((t for _, t in best.values()), key=lambda t: (t.n_km, t.e_km))


def download_tile(tile: Tile, cache_dir: Path) -> Path:
    folder = cache_dir / tile.collection
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / tile.asset_name
    if path.exists() and path.stat().st_size > 1024:
        return path
    tmp = path.with_suffix(path.suffix + f".part.{os.getpid()}")
    for attempt in range(5):
        try:
            with _session.get(tile.href, stream=True, timeout=120) as r:
                r.raise_for_status()
                with open(tmp, "wb") as f:
                    for chunk in r.iter_content(1 << 20):
                        if chunk:
                            f.write(chunk)
            if tmp.stat().st_size < 1024:
                raise IOError("tile too small")
            os.replace(tmp, path)
            return path
        except Exception:
            tmp.unlink(missing_ok=True)
            if attempt == 4:
                raise
            time.sleep(2**attempt)
    raise RuntimeError("unreachable")


def download_tiles(tiles: list[Tile], cache_dir: Path, workers: int = 8) -> dict[str, Path]:
    paths: dict[str, Path] = {}
    with cf.ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(download_tile, t, cache_dir): t for t in tiles}
        for fut in cf.as_completed(futs):
            t = futs[fut]
            paths[t.tile_key] = fut.result()
    return paths
