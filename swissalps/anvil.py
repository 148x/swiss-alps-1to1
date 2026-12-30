"""Minimal Anvil region writer for Minecraft Java 26.1.2 (DataVersion 4790).

No third-party NBT dependency: the chunk shape is fixed, so the bytes are
assembled directly and zlib-compressed per chunk.
"""
from __future__ import annotations

import struct
import zlib
from pathlib import Path

import numpy as np

from . import config as C

TAG_END = 0
TAG_BYTE = 1
TAG_SHORT = 2
TAG_INT = 3
TAG_LONG = 4
TAG_FLOAT = 5
TAG_DOUBLE = 6
TAG_BYTE_ARRAY = 7
TAG_STRING = 8
TAG_LIST = 9
TAG_COMPOUND = 10
TAG_INT_ARRAY = 11
TAG_LONG_ARRAY = 12

_INT = struct.Struct(">i")
_LONG = struct.Struct(">q")
_BYTE = struct.Struct(">b")


def _nbt_str(s: str) -> bytes:
    b = s.encode("utf-8")
    return struct.pack(">H", len(b)) + b


def _named(tag_id: int, name: str, payload: bytes) -> bytes:
    """A named tag (used inside compounds)."""
    return bytes([tag_id]) + _nbt_str(name) + payload


def _int_tag(name: str, v: int) -> bytes:
    return _named(TAG_INT, name, _INT.pack(v))


def _long_tag(name: str, v: int) -> bytes:
    return _named(TAG_LONG, name, _LONG.pack(v))


def _string_tag(name: str, v: str) -> bytes:
    return _named(TAG_STRING, name, _nbt_str(v))


def _byte_tag(name: str, v: int) -> bytes:
    return _named(TAG_BYTE, name, _BYTE.pack(v))


def _list_tag(name: str, elem_type: int, count: int, payload: bytes) -> bytes:
    return _named(TAG_LIST, name, bytes([elem_type]) + _INT.pack(count) + payload)


def _long_array_tag(name: str, arr: np.ndarray) -> bytes:
    a = np.ascontiguousarray(arr, dtype=">i8")
    return _named(TAG_LONG_ARRAY, name, _INT.pack(a.size) + a.tobytes())


def _compound(name: str, entries: bytes) -> bytes:
    """Named compound tag."""
    return _named(TAG_COMPOUND, name, entries + b"\x00")


def _compound_payload(entries: bytes) -> bytes:
    """Unnamed compound value (compound list elements, root payload)."""
    return entries + b"\x00"


# --- Section serialization ---------------------------------------------------
_BIOME = "minecraft:meadow"

# List<Compound> palette entries are compound payloads (no tag id/name).
def _palette_entry_payload(name: str) -> bytes:
    entries = _string_tag("Name", name)
    props = C.BLOCK_PROPERTIES.get(name)
    if props:
        prop_entries = b"".join(_string_tag(k, v) for k, v in sorted(props.items()))
        entries += _compound("Properties", prop_entries)
    return _compound_payload(entries)


_PALETTE_ENTRIES = b"".join(_palette_entry_payload(name) for name in C.SECTION_PALETTE)
_BLOCK_PALETTE_LIST = _list_tag("palette", TAG_COMPOUND, len(C.SECTION_PALETTE), _PALETTE_ENTRIES)
_BIOME_PALETTE_LIST = _list_tag("palette", TAG_STRING, 1, _nbt_str(_BIOME))
_BIOMES_COMPOUND = _compound("biomes", _BIOME_PALETTE_LIST)

_STONE_PALETTE_ENTRY = _compound_payload(_string_tag("Name", C.STONE))
_STONE_BLOCK_STATES = _compound(
    "block_states", _list_tag("palette", TAG_COMPOUND, 1, _STONE_PALETTE_ENTRY)
)


def _make_uniform_section(ysec: int) -> bytes:
    """Compound list element (payload only, no tag id/name)."""
    return _compound_payload(
        _byte_tag("Y", ysec) + _STONE_BLOCK_STATES + _BIOMES_COMPOUND
    )


_UNIFORM_SECTIONS = [
    _make_uniform_section(y) for y in range(C.MIN_SECTION, C.MAX_SECTION + 1)
]

# Mixed-section palette is fixed (air + all blocks), so 5 bits per entry.
_PALETTE_BITS = max(4, (len(C.SECTION_PALETTE) - 1).bit_length())  # 5
_VALUES_PER_LONG = 64 // _PALETTE_BITS  # 12
_LONG_COUNT = (4096 + _VALUES_PER_LONG - 1) // _VALUES_PER_LONG  # 342
_SHIFTS = (np.arange(_VALUES_PER_LONG, dtype=np.uint64) * _PALETTE_BITS).astype(np.uint64)


def _pack_mixed(arr: np.ndarray) -> np.ndarray:
    vals = arr.reshape(-1).astype(np.uint64)
    pad = _LONG_COUNT * _VALUES_PER_LONG - vals.size
    if pad:
        vals = np.concatenate([vals, np.zeros(pad, dtype=np.uint64)])
    vals = vals.reshape(_LONG_COUNT, _VALUES_PER_LONG)
    return np.bitwise_or.reduce(vals << _SHIFTS, axis=1)


def _make_mixed_section(ysec: int, arr: np.ndarray) -> bytes:
    packed = _pack_mixed(arr)
    data_tag = _named(
        TAG_LONG_ARRAY, "data", _INT.pack(packed.size) + packed.astype(">i8").tobytes()
    )
    block_states = _compound("block_states", _BLOCK_PALETTE_LIST + data_tag)
    return _compound_payload(_byte_tag("Y", ysec) + block_states + _BIOMES_COMPOUND)


# --- Heightmap packing -------------------------------------------------------
# ceilLog2(height + 1) == bit_length(height) for height=4064 -> 12 bits
_HM_BITS = C.WORLD_HEIGHT.bit_length()
_HM_LONGS = (256 * _HM_BITS + 63) // 64  # 48
_HM_POS = np.arange(256, dtype=np.int64) * _HM_BITS
_HM_WORD = _HM_POS // 64
_HM_SHIFT = (_HM_POS % 64).astype(np.uint64)
_HM_CROSS = _HM_SHIFT > np.uint64(64 - _HM_BITS)


def _pack_heightmap(top: np.ndarray) -> np.ndarray:
    vals = (top.astype(np.int64) - C.MIN_Y + 1).astype(np.uint64).reshape(-1)
    out = np.zeros(_HM_LONGS, dtype=np.uint64)
    np.bitwise_or.at(out, _HM_WORD, vals << _HM_SHIFT)
    if _HM_CROSS.any():
        cross = vals[_HM_CROSS] >> (np.uint64(64) - _HM_SHIFT[_HM_CROSS])
        np.bitwise_or.at(out, _HM_WORD[_HM_CROSS] + 1, cross)
    return out.astype(">i8")


# --- Chunk assembly ----------------------------------------------------------
_STONE_IDX = np.uint8(C.SECTION_BLOCK_INDEX[C.STONE])


def _assemble_section_blocks(
    ysec: int, top: np.ndarray, surf: np.ndarray, sub: np.ndarray
) -> np.ndarray:
    """Return (16,16,16) uint8 section block indices ordered Y,Z,X."""
    yy = (ysec * 16 + np.arange(16, dtype=np.int32))[:, None, None]
    t = top[None, :, :].astype(np.int32)
    s = surf[None, :, :]
    u = sub[None, :, :]
    arr = np.zeros((16, 16, 16), dtype=np.uint8)
    yb = np.broadcast_to(yy, (16, 16, 16))
    tb = np.broadcast_to(t, (16, 16, 16))
    arr[yb <= tb - 4] = _STONE_IDX
    mid = (yb >= tb - 3) & (yb < tb)
    if mid.any():
        arr[mid] = np.broadcast_to(u, (16, 16, 16))[mid]
    top_mask = yb == tb
    if top_mask.any():
        arr[top_mask] = np.broadcast_to(s, (16, 16, 16))[top_mask]
    return arr


def build_chunk_nbt(
    cx: int,
    cz: int,
    top: np.ndarray,
    surf: np.ndarray,
    sub: np.ndarray,
) -> bytes:
    """Build raw (uncompressed) chunk NBT. Arrays are (16z,16x)."""
    min_top = int(top.min())
    max_top = int(top.max())
    min_sec = C.MIN_SECTION
    max_sec = max_top // 16
    uniform_last = max(min_sec - 1, min(C.MAX_SECTION, (min_top - 19) // 16))

    parts: list[bytes] = []
    if uniform_last >= min_sec:
        for y in range(min_sec, uniform_last + 1):
            parts.append(_UNIFORM_SECTIONS[y - C.MIN_SECTION])
    for y in range(max(uniform_last + 1, min_sec), max_sec + 1):
        arr = _assemble_section_blocks(y, top, surf, sub)
        parts.append(_make_mixed_section(y, arr))
    sections = b"".join(parts)

    hm = _pack_heightmap(top)
    hm_compound = (
        _long_array_tag("MOTION_BLOCKING", hm)
        + _long_array_tag("MOTION_BLOCKING_NO_LEAVES", hm)
        + _long_array_tag("OCEAN_FLOOR", hm)
        + _long_array_tag("WORLD_SURFACE", hm)
    )
    structures = _compound("starts", b"") + _compound("References", b"")

    body = (
        _int_tag("DataVersion", C.DATA_VERSION)
        + _int_tag("xPos", cx)
        + _int_tag("zPos", cz)
        + _int_tag("yPos", C.MIN_SECTION)
        + _string_tag("Status", "minecraft:full")
        + _long_tag("LastUpdate", 0)
        + _list_tag("sections", TAG_COMPOUND, len(parts), sections)
        + _list_tag("block_entities", TAG_COMPOUND, 0, b"")
        + _list_tag("block_ticks", TAG_COMPOUND, 0, b"")
        + _list_tag("fluid_ticks", TAG_COMPOUND, 0, b"")
        + _long_tag("InhabitedTime", 0)
        + _compound("Heightmaps", hm_compound)
        + _byte_tag("isLightOn", 0)
        + _compound("structures", structures)
    )
    return b"\x0a" + _nbt_str("") + _compound_payload(body)


def _loc_bytes(offset: int, sectors: int) -> bytes:
    return struct.pack(">I", (offset << 8) | (sectors & 0xFF))


def write_region(
    path: Path,
    rx: int,
    rz: int,
    top_slice: np.ndarray,
    surf_slice: np.ndarray,
    sub_slice: np.ndarray,
    slice_x0: int,
    slice_z0: int,
) -> tuple[int, int]:
    """Write one r.rx.rz.mca from the slice arrays. Returns (chunks, bytes)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    chunks: list[bytes | None] = [None] * 1024
    chunk_count = 0
    for lcz in range(32):
        for lcx in range(32):
            cx = rx * 32 + lcx
            cz = rz * 32 + lcz
            bx = cx * 16
            bz = cz * 16
            xloc = bx - slice_x0
            zloc = bz - slice_z0
            if xloc < 0 or zloc < 0 or xloc + 16 > top_slice.shape[1] or zloc + 16 > top_slice.shape[0]:
                continue
            t = top_slice[zloc : zloc + 16, xloc : xloc + 16]
            s = surf_slice[zloc : zloc + 16, xloc : xloc + 16]
            u = sub_slice[zloc : zloc + 16, xloc : xloc + 16]
            raw = build_chunk_nbt(cx, cz, t, s, u)
            compressed = zlib.compress(raw, 6)
            # 4-byte length + 1-byte compression type + payload
            chunks[lcx + lcz * 32] = struct.pack(">I", len(compressed) + 1) + b"\x02" + compressed
            chunk_count += 1

    header = bytearray(8192)
    body = bytearray()
    sector = 2  # first two sectors are the 8 KiB header
    for idx, blob in enumerate(chunks):
        if blob is None:
            continue
        sectors = (len(blob) + 4095) // 4096
        if sectors > 255:
            raise ValueError(f"chunk at ({lcx},{lcz}) in r.{rx}.{rz} exceeds 255 sectors")
        header[idx * 4 : idx * 4 + 4] = _loc_bytes(sector, sectors)
        body.extend(blob)
        pad = sectors * 4096 - len(blob)
        if pad:
            body.extend(b"\x00" * pad)
        sector += sectors

    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "wb") as f:
        f.write(header)
        f.write(body)
    tmp.replace(path)
    return chunk_count, 8192 + len(body)
