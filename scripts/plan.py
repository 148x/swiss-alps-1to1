#!/usr/bin/env python3
"""Emit the slice matrix for GitHub Actions and print the world size estimate."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from swissalps import config as C  # noqa: E402


def all_slices() -> list[dict]:
    out = []
    for sz in range(C.SLICES_Z):
        for sx in range(C.SLICES_X):
            out.append(
                {
                    "sx": sx,
                    "sz": sz,
                    "name": f"s{sx:02d}-{sz:02d}",
                }
            )
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--matrix", action="store_true", help="print GitHub Actions matrix JSON")
    ap.add_argument("--estimate", action="store_true", help="print world statistics")
    ap.add_argument("--filter", default=os.environ.get("SLICE_FILTER", "all"))
    a = ap.parse_args()

    items = all_slices()
    if a.filter and a.filter.lower() != "all":
        wanted = {x.strip().removeprefix("s") for x in a.filter.split(",") if x.strip()}
        items = [i for i in items if i["name"] in wanted or f"{i['sx']},{i['sz']}" in wanted]
        if not items:
            raise SystemExit(f"no slices matched filter {a.filter!r}")

    if a.matrix:
        print(json.dumps({"include": items}))
        return 0

    if a.estimate:
        columns = C.WORLD_WIDTH * C.WORLD_DEPTH
        chunks = (C.WORLD_WIDTH // 16) * (C.WORLD_DEPTH // 16)
        regions = C.REGIONS_X * C.REGIONS_Z
        print(f"core map      : {C.MAP_WIDTH_M} x {C.MAP_DEPTH_M} blocks (1 block = 1 m)")
        print(f"region-aligned: {C.WORLD_WIDTH} x {C.WORLD_DEPTH} blocks")
        print(f"columns       : {columns:,}")
        print(f"chunks        : {chunks:,}")
        print(f"regions       : {regions:,}")
        print(f"height        : y={C.MIN_Y}..{C.MAX_Y} ({C.WORLD_HEIGHT} blocks), vertical={C.VERTICAL_MODE} x{C.VERT_SCALE:.5f}")
        print(f"slices        : {C.SLICE_COUNT} x {C.SLICE_REGIONS}x{C.SLICE_REGIONS} regions")
        print("reference     : Amon's Swiss Alps = 50,000 x 40,000 blocks, 132 GB")
        return 0

    for i in items:
        print(i["name"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
