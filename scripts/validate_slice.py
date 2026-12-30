#!/usr/bin/env python3
"""Validate a built slice zip with an independent NBT decode."""
from __future__ import annotations

import argparse
import io
import struct
import sys
import zipfile
import zlib
from pathlib import Path

import nbtlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from swissalps import config as C  # noqa: E402

REQUIRED = ("DataVersion", "xPos", "zPos", "yPos", "Status", "sections", "Heightmaps", "structures")


def chunk_blobs(region_bytes: bytes):
    if len(region_bytes) < 8192:
        return
    n = len(region_bytes)
    for idx in range(1024):
        loc = struct.unpack(">I", region_bytes[idx * 4 : idx * 4 + 4])[0]
        if loc == 0:
            continue
        sector, count = loc >> 8, loc & 0xFF
        if sector < 2 or sector * 4096 + 5 > n:
            raise ValueError(f"bad sector header idx={idx} sector={sector}")
        off = sector * 4096
        length = struct.unpack(">I", region_bytes[off : off + 4])[0]
        ctype = region_bytes[off + 4]
        payload = region_bytes[off + 5 : off + 4 + length]
        if ctype == 2:
            raw = zlib.decompress(payload)
        elif ctype == 1:
            import gzip

            raw = gzip.decompress(payload)
        else:
            raw = payload
        yield idx, raw


def check_chunk(raw: bytes, cx: int, cz: int) -> None:
    root = nbtlib.parse_nbt(io.BytesIO(raw))
    for k in REQUIRED:
        if k not in root:
            raise ValueError(f"chunk {cx},{cz} missing {k}")
    if int(root["DataVersion"]) != C.DATA_VERSION:
        raise ValueError(f"chunk {cx},{cz} DataVersion={root['DataVersion']}")
    if int(root["xPos"]) != cx or int(root["zPos"]) != cz:
        raise ValueError(f"chunk coords mismatch: header {cx},{cz} vs NBT {root['xPos']},{root['zPos']}")
    if str(root["Status"]) != "minecraft:full":
        raise ValueError(f"chunk {cx},{cz} Status={root['Status']}")
    if int(root["yPos"]) != C.MIN_SECTION:
        raise ValueError(f"chunk {cx},{cz} yPos={root['yPos']}")
    sections = root["sections"]
    if len(sections) == 0:
        raise ValueError(f"chunk {cx},{cz} has no sections")
    ys = [int(s["Y"]) for s in sections]
    if min(ys) < C.MIN_SECTION or max(ys) > C.MAX_SECTION:
        raise ValueError(f"chunk {cx},{cz} section Y out of range {min(ys)}..{max(ys)}")
    for s in sections:
        bs = s["block_states"]
        pal = bs["palette"]
        if len(pal) > 1 and "data" not in bs:
            raise ValueError(f"chunk {cx},{cz} y={s['Y']} palette={len(pal)} without data")
        if "biomes" not in s or "palette" not in s["biomes"]:
            raise ValueError(f"chunk {cx},{cz} y={s['Y']} missing biomes palette")
    hm = root["Heightmaps"]
    for name in ("MOTION_BLOCKING", "MOTION_BLOCKING_NO_LEAVES", "OCEAN_FLOOR", "WORLD_SURFACE"):
        if name not in hm:
            raise ValueError(f"chunk {cx},{cz} missing heightmap {name}")
        if len(hm[name]) != 48:
            raise ValueError(f"chunk {cx},{cz} heightmap {name} len={len(hm[name])} expected 48")
    st = root["structures"]
    if "starts" not in st:
        raise ValueError(f"chunk {cx},{cz} structures missing starts")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--zip", type=Path, required=True)
    ap.add_argument("--sample", type=int, default=3, help="chunks to deep-check per region")
    a = ap.parse_args()

    total_regions = total_chunks = checked = 0
    total_bytes = 0
    with zipfile.ZipFile(a.zip) as zf:
        for info in zf.infolist():
            if not info.filename.endswith(".mca"):
                continue
            total_regions += 1
            data = zf.read(info)
            total_bytes += len(data)
            sample_slots = set()
            if a.sample > 0:
                present = []
                for idx in range(1024):
                    if struct.unpack(">I", data[idx * 4 : idx * 4 + 4])[0] != 0:
                        present.append(idx)
                step = max(1, len(present) // a.sample)
                sample_slots = set(present[::step][: a.sample])
            for idx, raw in chunk_blobs(data):
                total_chunks += 1
                if idx in sample_slots:
                    stem = info.filename.rsplit("/", 1)[-1][2:-4]  # rx.rz
                    rx, rz = (int(x) for x in stem.split("."))
                    cx = rx * 32 + (idx % 32)
                    cz = rz * 32 + (idx // 32)
                    check_chunk(raw, cx, cz)
                    checked += 1
    print(
        f"OK {a.zip.name}: regions={total_regions} chunks={total_chunks} "
        f"deep_checked={checked} region_bytes={total_bytes:,}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
