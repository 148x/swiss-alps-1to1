#!/usr/bin/env python3
"""Create the world template (level.dat, data, datapack) with a real 26.1.2 server.

Runs in GitHub Actions only. Requires Java 25 on PATH.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import os
import shutil
import struct
import subprocess
import sys
import time
import zipfile
import zlib
from pathlib import Path

import nbtlib
import requests

ROOT = Path(__file__).resolve().parents[1]
MC_VERSION = "26.1.2"
PACK_NAME = "swissalps-height4064"
SPAWN = (25000, 1500, 20000)
MIN_SECTION = -127


def fetch_json(session: requests.Session, url: str) -> dict:
    r = session.get(url, timeout=60)
    r.raise_for_status()
    return r.json()


def download_server(work: Path) -> Path:
    work.mkdir(parents=True, exist_ok=True)
    s = requests.Session()
    s.headers["User-Agent"] = "swiss-alps-1to1-builder"
    manifest = fetch_json(s, "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json")
    ver = next(v for v in manifest["versions"] if v["id"] == MC_VERSION)
    meta = fetch_json(s, ver["url"])
    srv = meta["downloads"]["server"]
    print(f"server {MC_VERSION}: {srv['url']} ({srv['size']} bytes)", flush=True)
    jar = work / "server.jar"
    h = hashlib.sha1()
    with s.get(srv["url"], stream=True, timeout=300) as r:
        r.raise_for_status()
        with open(jar, "wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
                h.update(chunk)
    if h.hexdigest() != srv["sha1"]:
        raise RuntimeError("server jar sha1 mismatch")
    return jar


def run_server(server_dir: Path, jar: Path, timeout: int = 420, log_path: Path | None = None) -> str:
    cmd = ["java", "-Xms1G", "-Xmx2G", "-jar", str(jar), "nogui"]
    proc = subprocess.Popen(
        cmd,
        cwd=server_dir,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )
    lines: list[str] = []
    done = False
    deadline = time.time() + timeout
    assert proc.stdout is not None and proc.stdin is not None
    try:
        while time.time() < deadline:
            line = proc.stdout.readline()
            if line:
                lines.append(line)
                print("SRV " + line.rstrip(), flush=True)
                if "Done (" in line:
                    done = True
                    proc.stdin.write("stop\n")
                    proc.stdin.flush()
                    break
            elif proc.poll() is not None:
                break
        if not done:
            proc.kill()
            raise RuntimeError("server did not reach Done() within timeout")
        proc.wait(timeout=180)
    finally:
        if proc.poll() is None:
            proc.kill()
        if log_path is not None:
            log_path.write_text("".join(lines))
    bad = [
        l
        for l in lines
        if any(
            k in l
            for k in (
                "Failed to load",
                "Couldn't load",
                "Encountered an unexpected exception",
                "ChunkLoadException",
                "Corrupt chunk",
            )
        )
    ]
    if bad:
        raise RuntimeError("server errors:\n" + "\n".join(bad[:20]))
    if proc.returncode != 0:
        raise RuntimeError(f"server exit code {proc.returncode}")
    return "".join(lines)


def edit_level_dat(world: Path) -> None:
    level_path = world / "level.dat"
    f = nbtlib.load(level_path)
    data = f["Data"]
    data["LevelName"] = nbtlib.String("Swiss Alps 1:1")
    data["GameType"] = nbtlib.Int(1)
    data["allowCommands"] = nbtlib.Byte(1)
    data["spawn"] = nbtlib.Compound(
        {
            "dimension": nbtlib.String("minecraft:overworld"),
            "pos": nbtlib.IntArray([SPAWN[0], SPAWN[1], SPAWN[2]]),
            "yaw": nbtlib.Float(0.0),
            "pitch": nbtlib.Float(0.0),
        }
    )
    pack_entry = f"file/{PACK_NAME}"
    packs = data.get("DataPacks")
    enabled = [str(s) for s in packs.get("Enabled", [])] if packs is not None else []
    disabled = [str(s) for s in packs.get("Disabled", [])] if packs is not None else []
    if "vanilla" not in enabled:
        enabled.insert(0, "vanilla")
    if pack_entry not in enabled:
        enabled.append(pack_entry)
    disabled = [s for s in disabled if s != pack_entry]
    data["DataPacks"] = nbtlib.Compound(
        {
            "Enabled": nbtlib.List[nbtlib.String]([nbtlib.String(s) for s in enabled]),
            "Disabled": nbtlib.List[nbtlib.String]([nbtlib.String(s) for s in disabled]),
        }
    )
    f.save(level_path)
    print(f"level.dat: name=Swiss Alps 1:1 spawn={SPAWN} packs={enabled}", flush=True)
    print("level.dat keys:", sorted(str(k) for k in data.keys()), flush=True)


def read_first_chunk(region_dir: Path):
    regions = sorted(region_dir.glob("r.*.*.mca"))
    if not regions:
        raise RuntimeError(f"no region files in {region_dir}")
    for reg in regions:
        raw = reg.read_bytes()
        if len(raw) < 8192:
            continue
        for idx in range(1024):
            loc = struct.unpack(">I", raw[idx * 4 : idx * 4 + 4])[0]
            if loc == 0:
                continue
            sector, count = loc >> 8, loc & 0xFF
            if sector * 4096 + 5 > len(raw):
                continue
            length = struct.unpack(">I", raw[sector * 4096 : sector * 4096 + 4])[0]
            ctype = raw[sector * 4096 + 4]
            payload = raw[sector * 4096 + 5 : sector * 4096 + 4 + length]
            if ctype == 1:
                data = __import__("gzip").decompress(payload)
            elif ctype == 2:
                data = zlib.decompress(payload)
            else:
                data = payload
            if data[:1] != b"\x0a":
                continue
            root = nbtlib.parse_nbt(io.BytesIO(data))
            return reg.name, root
    raise RuntimeError("no parseable chunks found")


def is_overworld_region(rel: Path) -> bool:
    parts = rel.parts
    return (
        len(parts) >= 4
        and parts[0] == "dimensions"
        and parts[1] == "minecraft"
        and parts[2] == "overworld"
        and parts[3] in ("region", "entities", "poi")
    )


def zip_template(world: Path, out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".zip.tmp")
    count = 0
    with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True) as zf:
        for path in sorted(world.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(world)
            if is_overworld_region(rel):
                continue
            if rel.name in ("session.lock", "level.dat_old", "level.dat_new"):
                continue
            zf.write(path, arcname=str(rel))
            count += 1
    os.replace(tmp, out)
    print(f"template: {count} files, {out.stat().st_size} bytes -> {out}", flush=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", type=Path, default=Path("/tmp/template-work"))
    ap.add_argument("--out", type=Path, default=ROOT / "dist" / "world-template.zip")
    a = ap.parse_args()

    if a.work.exists():
        shutil.rmtree(a.work)
    server_dir = a.work / "server"
    world = server_dir / "world"
    server_dir.mkdir(parents=True, exist_ok=True)
    shutil.copytree(ROOT / "datapack", world / "datapacks" / PACK_NAME)

    jar = download_server(a.work)
    (server_dir / "eula.txt").write_text("eula=true\n")
    (server_dir / "server.properties").write_text(
        "\n".join(
            [
                "level-name=world",
                "level-type=minecraft:flat",
                "generate-structures=false",
                "online-mode=false",
                "difficulty=peaceful",
                "gamemode=creative",
                "force-gamemode=true",
                "spawn-protection=0",
                "view-distance=2",
                "simulation-distance=2",
                "max-players=1",
                "allow-nether=false",
                "enable-command-block=false",
                "spawn-npcs=false",
                "spawn-animals=false",
                "spawn-monsters=false",
                "motd=Swiss Alps template",
                "",
            ]
        )
    )

    print("boot 1: create world skeleton...", flush=True)
    run_server(server_dir, jar, log_path=a.work / "boot1.log")
    if not (world / "level.dat").exists():
        raise RuntimeError("server did not create level.dat")

    edit_level_dat(world)
    ow = world / "dimensions" / "minecraft" / "overworld"
    if ow.exists():
        shutil.rmtree(ow)
    print("boot 2: generate spawn chunks with 4064-height overworld...", flush=True)
    log2 = run_server(server_dir, jar, log_path=a.work / "boot2.log")
    print("world tree:", flush=True)
    for p in sorted(world.rglob("*")):
        print("  ", p.relative_to(world), flush=True)

    region_dir = ow / "region"
    reg_name, root = read_first_chunk(region_dir)
    ypos = int(root.get("yPos", -999))
    print(
        f"server chunk from {reg_name}: DataVersion={root.get('DataVersion')} "
        f"xPos={root.get('xPos')} zPos={root.get('zPos')} yPos={ypos} "
        f"Status={root.get('Status')} keys={sorted(str(k) for k in root.keys())}",
        flush=True,
    )
    sections = root.get("sections", [])
    ys = [int(s.get("Y", 0)) for s in sections]
    print(
        f"server chunk sections: count={len(sections)} Y={min(ys) if ys else None}..{max(ys) if ys else None}",
        flush=True,
    )
    if ypos != MIN_SECTION:
        raise RuntimeError(f"world height override not active: chunk yPos={ypos}, expected {MIN_SECTION}")

    zip_template(world, a.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
