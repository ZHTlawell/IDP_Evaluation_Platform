"""Generate the list of variation sequences supported by the bundled font.
No third-party Python dependencies; read OpenType cmap format 14.
Run from the project root after downloading the pinned upstream font.
"""
from pathlib import Path
import hashlib
import json
import struct

ROOT = Path(__file__).resolve().parents[1]
FONT = ROOT / "frontend/public/fonts/NotoSansCJKjp-Regular.otf"
OUTPUT = ROOT / "frontend/src/assets/japanese-ivs.json"


def variation_map(data: bytes) -> dict[str, list[int]]:
    def u16(p): return struct.unpack_from(">H", data, p)[0]
    def u24(p): return int.from_bytes(data[p:p+3], "big")
    def u32(p): return struct.unpack_from(">I", data, p)[0]
    cmap = next(u32(p+8) for p in range(12, 12+16*u16(4), 16)
                if data[p:p+4] == b"cmap")
    table = next(cmap+u32(p+4) for p in range(cmap+4, cmap+4+8*u16(cmap+2), 8)
                 if u16(cmap+u32(p+4)) == 14)
    variants = {}
    for i in range(u32(table+6)):
        p = table+10+11*i
        vs, default, explicit = u24(p), u32(p+3), u32(p+7)
        if not 0xE0100 <= vs <= 0xE01EF:
            continue
        def add(base):
            variants.setdefault(chr(base), set()).add(vs)
        if default:
            q = table+default
            for r in range(q+4, q+4+4*u32(q), 4):
                for base in range(u24(r), u24(r)+data[r+3]+1):
                    add(base)
        if explicit:
            q = table+explicit
            for r in range(q+4, q+4+5*u32(q), 5):
                add(u24(r))
    return {k: sorted(v) for k,v in sorted(variants.items())}


if __name__ == "__main__":
    data = FONT.read_bytes()
    variants = variation_map(data)
    assert {0xE0100, 0xE0101} <= set(variants["\u8fbb"])
    OUTPUT.write_text(json.dumps(variants, ensure_ascii=False, separators=(",", ":"))+"\n",
                      encoding="utf-8")
    print("SHA256", hashlib.sha256(data).hexdigest())
    print("Bases", len(variants), "Sequences", sum(map(len, variants.values())))
    print("U+8FBB", [hex(v) for v in variants["\u8fbb"]])
