#!/usr/bin/env python3
"""Build one release slice: 8x8 regions = 4096x4096 blocks = 16.8 M columns."""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from swissalps import config as C  # noqa: E402
from swissalps.builder import build_slice, slice_name  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sx", type=int, required=True)
    ap.add_argument("--sz", type=int, required=True)
    ap.add_argument("--work", type=Path, default=Path("/tmp/swiss-work"))
    ap.add_argument("--dist", type=Path, default=ROOT / "dist")
    ap.add_argument("--cache", type=Path, default=Path("/tmp/swiss-cache"))
    a = ap.parse_args()

    def log(msg: str) -> None:
        print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)

    log(f"target Minecraft {C.MC_VERSION} DataVersion {C.DATA_VERSION}")
    log(f"vertical mode={C.VERTICAL_MODE} scale={C.VERT_SCALE:.6f} min_y={C.MIN_Y} max_y={C.MAX_Y}")
    out = build_slice(a.sx, a.sz, a.work, a.dist, a.cache, log=log)
    log(f"OK {slice_name(a.sx, a.sz)} -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
