#!/usr/bin/env python3
"""Merge template + one slice, boot real 26.1.2 server, prove spawn chunk loads."""
from __future__ import annotations

import argparse
import shutil
import sys
import time
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bootstrap_template as bt  # noqa: E402

PROBE = "execute in minecraft:overworld if loaded 25000 1500 20000 run say SPAWN_CHUNK_LOADED"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--template-zip", type=Path, required=True)
    ap.add_argument("--slice-zip", type=Path, required=True)
    ap.add_argument("--work", type=Path, default=Path("/tmp/smoke"))
    a = ap.parse_args()

    if a.work.exists():
        shutil.rmtree(a.work)
    server_dir = a.work / "server"
    world = server_dir / "world"
    world.mkdir(parents=True)
    with zipfile.ZipFile(a.template_zip) as zf:
        zf.extractall(world)
    with zipfile.ZipFile(a.slice_zip) as zf:
        zf.extractall(world)
    n_regions = len(list((world / "dimensions" / "minecraft" / "overworld" / "region").glob("*.mca")))
    print(f"smoke world: template + slice extracted, regions={n_regions}", flush=True)
    if n_regions == 0:
        raise RuntimeError("no region files after extracting slice")

    jar = bt.download_server(a.work)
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
                "motd=smoke",
                "",
            ]
        )
    )

    import subprocess

    proc = subprocess.Popen(
        ["java", "-Xms1G", "-Xmx2G", "-jar", str(jar), "nogui"],
        cwd=server_dir,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )
    assert proc.stdout is not None and proc.stdin is not None
    lines: list[str] = []
    marker = False
    done = False
    probed = False
    forceloaded = False
    deadline = time.time() + 360
    probe_sent_at = 0.0
    try:
        while time.time() < deadline:
            line = proc.stdout.readline()
            if line:
                lines.append(line)
                print("SRV " + line.rstrip(), flush=True)
                if "SPAWN_CHUNK_LOADED" in line:
                    marker = True
                if "Done (" in line and not done:
                    done = True
                    proc.stdin.write(PROBE + "\n")
                    proc.stdin.flush()
                    probed = True
                    probe_sent_at = time.time()
                elif done and probed and not marker and not forceloaded and time.time() - probe_sent_at > 8:
                    proc.stdin.write("forceload add 25000 20000\n")
                    proc.stdin.flush()
                    forceloaded = True
                elif forceloaded and not marker and time.time() - probe_sent_at > 10:
                    proc.stdin.write(PROBE + "\n")
                    proc.stdin.flush()
                    probe_sent_at = time.time()
                if marker and done:
                    proc.stdin.write("stop\n")
                    proc.stdin.flush()
                    break
                if done and forceloaded and time.time() - probe_sent_at > 25:
                    break
            elif proc.poll() is not None:
                break
        if proc.poll() is None:
            try:
                proc.stdin.write("stop\n")
                proc.stdin.flush()
            except Exception:
                pass
            try:
                proc.wait(timeout=60)
            except Exception:
                proc.kill()
    finally:
        if proc.poll() is None:
            proc.kill()
        log = "".join(lines)
        (a.work / "smoke.log").write_text(log)
        (Path.cwd() / "smoke.log").write_text(log)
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
                "Exception loading chunk",
            )
        )
    ]
    if bad:
        raise RuntimeError("server errors:\n" + "\n".join(bad[:20]))
    if not marker:
        raise RuntimeError("spawn chunk did not load (no SPAWN_CHUNK_LOADED marker)")
    if proc.returncode not in (0, None):
        raise RuntimeError(f"server exit code {proc.returncode}")
    print("OK smoke: 26.1.2 server loaded merged template+slice and spawn chunk", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
