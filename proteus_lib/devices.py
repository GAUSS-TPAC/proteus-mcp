"""Device pin tables from embedded ROOT.DSN library or raw .LIB device blobs, plus sheet pin geometry."""
from __future__ import annotations

import re
import struct

from .dsn import DsnError, Sheet

GLYPH_LENGTH = {
    "$PINSHORT": 254000,
    "$PINDEFAULT": 508000,
    "$PININVERT": 508000,
    "$PINPOSCLK": 508000,
    "$PINNEGCLK": 508000,
    "$PINBUS": 508000,
    "$PINIECANLG": 508000,
    "$PINIECBIDIR": 508000,
    "$PINIECDUAL": 508000,
    "$PINIECHASH": 508000,
    "$PINIECIPANLG": 508000,
    "$PINIECLEFT": 508000,
    "$PINIECNEGCLK": 508000,
    "$PINIECNEGDUAL": 508000,
    "$PINIECNEGIP": 508000,
    "$PINIECNEGOP": 508000,
    "$PINIECNEGSIGOP": 508000,
    "$PINIECPOSCLK": 508000,
    "$PINIECRIGHT": 508000,
}


def transform(point, angle: int = 0, mirror: int = 0) -> list[int]:
    x, y = point
    if mirror & 1:
        x = -x
    if mirror & 2:
        y = -y
    angle %= 3600
    if angle == 0:
        return [x, y]
    if angle == 900:
        return [-y, x]
    if angle == 1800:
        return [-x, -y]
    if angle == 2700:
        return [y, -x]
    raise DsnError(f"non-orthogonal angle {angle / 10} degrees")


def _cstr(data: bytes, pos: int) -> tuple[str, int]:
    end = data.index(b"\0", pos)
    return data[pos:end].decode("latin-1"), end + 1


def parse_pin_table_from_blob(blob: bytes, count: int | None = None) -> list[dict]:
    """Parse pin records directly from a Proteus .LIB device blob (starting at its u32 size field)."""
    if len(blob) < 10:
        raise DsnError("device blob too short")
    if count is None:
        _, _, count = struct.unpack_from("<IIH", blob, 0)
    if count == 0:
        return []
    origin = blob.find(b"$MKRORIGIN\0")
    search_start = origin if origin >= 0 else 0
    pos_marker = search_start
    while True:
        p = blob.find(b"$PIN", pos_marker)
        if p < 0 or p < 16:
            raise DsnError("no pin table found in device blob")
        pos_marker = p + 4
        pos, result = p - 16, []
        try:
            for _ in range(count):
                if blob[pos + 16 : pos + 20] != b"$PIN":
                    raise ValueError
                flags = blob[pos : pos + 4]
                x, y, angle, mirror = struct.unpack_from("<iihH", blob, pos + 4)
                glyph, q = _cstr(blob, pos + 16)
                name, q = _cstr(blob, q)
                number, q = _cstr(blob, q)
                result.append({
                    "name": name,
                    "number": number,
                    "glyph": glyph,
                    "anchor": [x, y],
                    "angle": angle,
                    "mirror": mirror,
                    "flags": flags.hex(),
                })
                pos = q
            return result
        except (ValueError, struct.error, IndexError):
            continue


def pin_table(sheet: Sheet, device: str, count: int) -> list[dict]:
    """The `count` pins of `device`, in pointer-slot order, searched within the exact embedded device record."""
    data, limit = sheet.data, sheet.circuit
    key = bytes([len(device)]) + device.encode("latin-1")
    start = 0
    while True:
        i = data.find(key, start, limit)
        if i < 0:
            raise DsnError(f"no pin table for device {device!r} in the embedded library")
        start = i + 1
        off = i + len(key)
        if off + 8 > limit:
            continue
        _ts, rec_sz = struct.unpack_from("<II", data, off)
        if rec_sz < 16 or off + 4 + rec_sz > limit:
            continue
        blob = data[off + 4 : off + 4 + rec_sz]
        try:
            return parse_pin_table_from_blob(blob, count)
        except DsnError:
            continue


def default_props(sheet: Sheet, device: str) -> bytes:
    """A device's default instance property text, from the {*COMPONENT} section of its embedded record:
    one {KEY=VALUE} line per property, except VALUE and PACKAGE=NULL (as the library index does)."""
    data, limit = sheet.data, sheet.circuit
    key = bytes([len(device)]) + device.encode("latin-1")
    at = data.find(key, 0, limit)
    while at >= 0:
        sec = data.find(b"{*COMPONENT}\n", at, limit)
        nxt = data.find(key, at + 1, limit)
        if sec >= 0 and (nxt < 0 or sec < nxt):
            body = data[sec + len(b"{*COMPONENT}\n"):limit]
            end = min(i for i in (body.find(b"{*"), body.find(b"\x00"), len(body)) if i >= 0)
            lines = []
            for line in body[:end].decode("latin-1").splitlines():
                m = re.match(r"\{([^=}]+)=([^}]*)\}", line)
                if not m:
                    continue
                k, v = m.group(1).strip().upper(), m.group(2).strip().upper()
                if k == "VALUE" or (k == "PACKAGE" and v == "NULL"):
                    continue
                lines.append(line)
            return "".join(l + "\n" for l in lines).encode("latin-1")
        at = nxt
    raise DsnError(f"no embedded definition for device {device!r}")


def pins_from_table(
    table: list[dict],
    origin: list[int],
    angle: int = 0,
    mirror: int = 0,
    pointers: list[int] | None = None,
    device_name: str = "",
) -> list[dict]:
    ptrs = pointers if pointers is not None else [0] * len(table)
    out = []
    for slot, (pin, ptr) in enumerate(zip(table, ptrs)):
        hidden = not (int(pin["flags"][2:4], 16) & 2)
        if pin["glyph"] not in GLYPH_LENGTH and not hidden:
            raise DsnError(f"{device_name}: pin {pin['name']} has an unknown pin glyph {pin['glyph']}")
        length = GLYPH_LENGTH.get(pin["glyph"], 0)
        off = transform([-length, 0], pin["angle"], pin["mirror"])
        local = [pin["anchor"][0] + off[0], pin["anchor"][1] + off[1]]
        v = transform(local, angle, mirror)
        d = transform(transform([-1, 0], pin["angle"], pin["mirror"]), angle, mirror)
        out.append({
            "slot": slot,
            "name": pin["name"],
            "number": pin["number"],
            "glyph": pin["glyph"],
            "xy": [origin[0] + v[0], origin[1] + v[1]],
            "out": d,
            "connected": bool(ptr),
            "bus": pin["glyph"] == "$PINBUS",
            "hidden": hidden,
        })
    return out


def pins(sheet: Sheet, component: dict) -> list[dict]:
    """Pins of a placed component with their sheet coordinates and connection state."""
    table = pin_table(sheet, component["device"], len(component["pointers"]))
    angle, mirror = struct.unpack("<hH", component["transform"])
    return pins_from_table(table, component["origin"], angle, mirror, component["pointers"], component["device"])


def _norm(name: str) -> str:
    return name.replace("$", "").strip().upper()


def find_pin(sheet: Sheet, ref: str, pin: str) -> tuple[dict, dict]:
    """(component, pin) by reference and pin name, pin number, or unique slash-delimited alias (e.g. TXD, A0)."""
    comp = sheet.component(ref)
    table = pins(sheet, comp)
    want = _norm(pin)
    hits = (
        [p for p in table if _norm(p["name"]) == want]
        or [p for p in table if _norm(p["number"]) == want]
        or [p for p in table if want in [_norm(tok) for tok in p["name"].split("/")]]
    )
    if len(hits) != 1:
        desc = [f"{p['name']}({p['number']})" if p["number"] else p["name"] for p in table if not p["hidden"]]
        raise DsnError(f"{ref} has no unique pin {pin!r}; visible pins: {desc}")
    return comp, hits[0]
