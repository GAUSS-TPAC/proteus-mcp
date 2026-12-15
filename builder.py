"""Direct Proteus 8.6 .pdsprj schematic builder, device embedder, and surgical editor."""
from __future__ import annotations

from pathlib import Path
import re
import shutil
import struct
import tempfile
from typing import Any

from env import blank_template, proteus_property_value
from lib_index import get_index
from proteus_lib import cdb, devices, dsn, pdsprj, schematic as sch
from proteus_lib.analogue_graph import add_graph

GRID = dsn.GRID

STYLE_ID = bytes.fromhex(
    "48d00500c0190300000000000120ff0144656661756c7420466f6e7400434f4d504f4e454e542049440000000000"
)
STYLE_VAL = bytes.fromhex(
    "30e00300c0190300000000000120ff0144656661756c7420466f6e7400434f4d504f4e454e542056414c55450000000000"
)
STYLE_SUB = bytes.fromhex(
    "30e00300c0190300000000000020ff0044656661756c7420466f6e7400535542434b54204e414d450000000000"
)
STYLE_PRP = bytes.fromhex(
    "30e00300c0190300000000000120ff0144656661756c7420466f6e740050524f504552544945530000000000"
)
PROBE_STYLE = sch._GEN_STYLE[0].replace(b"GENERATOR LABEL", b"VPROBE LABEL")

_ROTATIONS = {0: 0, 90: 900, 180: 1800, 270: 2700}
_MIRRORS = {"none": 0, "": 0, "x": 1, "y": 2, "xy": 3}


def _grid_pt(pt: list[float] | tuple[float, float]) -> list[int]:
    return [round(float(pt[0]) * GRID), round(float(pt[1]) * GRID)]


def _parse_embedded_block2(raw: bytes, sig: int) -> tuple[int, int, list[tuple[str, bytes]]]:
    """Return (b2_start, b2_end, [(name, full_record_bytes), ...]) for ROOT.DSN embedded devices."""
    b1_start = raw.index(b"\xfe\xff") + 2
    cur = b1_start
    while cur < sig and raw[cur] != 0:
        n = raw[cur]
        _, sz = struct.unpack_from("<II", raw, cur + 1 + n)
        cur += 1 + n + 4 + sz
    if raw[cur : cur + 3] != b"\x00\xfe\xff":
        raise dsn.DsnError("Unexpected embedded library separator before device block.")
    b2_start = cur + 3
    cur = b2_start
    records: list[tuple[str, bytes]] = []
    while cur < sig and raw[cur] != 0:
        rec_start = cur
        n = raw[cur]
        nm = raw[cur + 1 : cur + 1 + n].decode("latin-1")
        _, sz = struct.unpack_from("<II", raw, cur + 1 + n)
        cur += 1 + n + 4 + sz
        records.append((nm, raw[rec_start:cur]))
    return b2_start, cur, records


def list_embedded_devices(project: str | Path) -> list[str]:
    raw = pdsprj.entries(project)["ROOT.DSN"]
    sheet = dsn.parse(raw)
    _, _, records = _parse_embedded_block2(raw, sheet.circuit)
    return [nm for nm, _ in records]


def embed_device_bytes(raw: bytes, dev_name: str, timestamp: int, blob: bytes) -> tuple[bytes, bool]:
    """Embed a .LIB device record into ROOT.DSN (relocating directory & any existing sheet wire pointers)."""
    sheet = dsn.parse(raw)
    _, _, records = _parse_embedded_block2(raw, sheet.circuit)
    if any(nm.upper() == dev_name.upper() for nm, _ in records):
        return raw, False
    records.append((dev_name, dsn._pstr(dev_name) + struct.pack("<I", timestamp) + blob))
    return _rewrite_embedded_devices(raw, records), True


def strip_user_devices(raw: bytes) -> bytes:
    """Keep only the system devices ($I... instruments) in ROOT.DSN's embedded library (template making)."""
    sheet = dsn.parse(raw)
    _, _, records = _parse_embedded_block2(raw, sheet.circuit)
    return _rewrite_embedded_devices(raw, [r for r in records if r[0].startswith("$")])


def _rewrite_embedded_devices(raw: bytes, records: list[tuple[str, bytes]]) -> bytes:
    """Replace the embedded device block with `records` ($ devices first, then by name) and relocate."""
    sheet = dsn.parse(raw)
    sig = sheet.circuit
    b2_start, b2_end, _ = _parse_embedded_block2(raw, sig)
    sys_recs = sorted([r for r in records if r[0].startswith("$")], key=lambda x: x[0])
    usr_recs = sorted([r for r in records if not r[0].startswith("$")], key=lambda x: x[0])
    new_b2 = b"".join(rec for _, rec in sys_recs + usr_recs)
    delta = len(new_b2) - (b2_end - b2_start)

    updated = bytearray(raw[:b2_start] + new_b2 + raw[b2_end:])
    dir_ptr_at = sig - 4 + delta
    dir_off = struct.unpack_from("<I", updated, dir_ptr_at)[0]
    struct.pack_into("<I", updated, dir_ptr_at, dir_off + delta)

    r = dsn.Reader(bytes(updated), dir_off + delta)
    count = r.u16()
    later_sheets: list[int] = []
    for _ in range(count):
        r.u32()
        r.read(r.u8())
        r.u16()
        at = r.offset
        old_sh = r.u32()
        struct.pack_into("<I", updated, at, old_sh + delta)
        if old_sh > sheet.end:
            later_sheets.append(old_sh)

    # Relocate any wire pointers on later sheets if present
    ordered = sorted(set(later_sheets))
    for i, old_sh in enumerate(ordered):
        begin = raw.find(dsn.OBJECTS, old_sh) + len(dsn.OBJECTS)
        limit = ordered[i + 1] if i + 1 < len(ordered) else dir_off
        if b"WIRE\x00" not in raw[begin:limit]:
            continue
        rr = dsn.Reader(raw, begin)
        objs = []
        while raw[rr.offset] != 0xFF:
            objs.append(dsn.read_object(raw, rr))
        if any(o.get("pointers") for o in objs):
            shifted = b"".join(
                dsn.WRITERS[o["type"]](o, lambda p: p + delta if p else 0) for o in objs
            )
            updated[begin + delta : rr.offset + delta] = shifted

    # Relocate root sheet wires via Sheet.build()!
    if sheet.wires():
        sh2 = dsn.Sheet(
            bytes(updated),
            sheet.circuit + delta,
            sheet.begin + delta,
            sheet.end + delta,
            sheet.objects,
        )
        rebuilt = sh2.build()
        dsn.parse(rebuilt)
        return rebuilt

    out = bytes(updated)
    dsn.parse(out)
    return out


def embed_device(project: str | Path, device: str, library: str = "") -> dict[str, Any]:
    """Ensure `device` from installed Proteus .LIB files is embedded into `project`."""
    idx = get_index()
    entry = idx.resolve(device, library)
    blob = idx.read_blob(entry)
    files = pdsprj.entries(project)
    updated, added = embed_device_bytes(files["ROOT.DSN"], entry.name, entry.timestamp, blob)
    if added:
        pdsprj.replace(project, {"ROOT.DSN": updated})
    return {"device": entry.name, "library": entry.library, "newly_embedded": added}


def set_rails(project: str | Path, rails: list[dict[str, Any]]) -> dict[str, Any]:
    """Write SCRIPTS/PWRRAILS.DAT with explicit rail voltages (e.g. VCC=5V, +12V=12V)."""
    lines = ["{*RAILS}"]
    has_gnd = False
    for r in rails:
        name = str(r["name"]).strip()
        volts = float(r["volts"])
        if name.upper() == "GND":
            has_gnd = True
        lines.append(f"{{{name}={volts:g},POWER}}")
    if not has_gnd:
        lines.append("{GND=0,POWER}")
    lines.append("{*BINDINGS}")
    payload = ("\n".join(lines) + "\n").encode("ascii")
    pdsprj.replace(project, {"SCRIPTS/PWRRAILS.DAT": payload})
    return {"rails": rails}


def create_project(
    dest: str | Path,
    overwrite: bool = False,
    rails: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Create a brand-new blank .pdsprj (installed Proteus format: 8.6 or 8.4) ready for placement & wiring."""
    dst = Path(dest).resolve()
    if dst.suffix.lower() != ".pdsprj":
        raise ValueError("Destination project path must end with .pdsprj")
    if dst.exists() and not overwrite:
        raise FileExistsError(f"Project already exists: {dst} (pass overwrite=True to replace)")
    template = blank_template()
    if not template.exists():
        raise FileNotFoundError(f"Blank template missing: {template}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(template, dst)
    if rails:
        set_rails(dst, rails)
    sheet = sch.load(dst)
    w, h = sheet.size()
    return {
        "project": str(dst),
        "sheet_grid_bounds": {"x": [-w / 2 / GRID, w / 2 / GRID], "y": [-h / 2 / GRID, h / 2 / GRID]},
        "rails": rails or [],
    }


def _next_auto_ref(sheet: dsn.Sheet, prefix: str) -> str:
    used = {o["labels"][0]["text"].upper() for o in sheet.components() if o["labels"][0]["text"]}
    used |= {r.split(":")[0] for r in used}
    base = prefix or "U"
    n = 1
    while f"{base}{n}".upper() in used:
        n += 1
    return f"{base}{n}"


def _build_component_record(
    sheet: dsn.Sheet,
    dev_name: str,
    meta: dict[str, Any],
    x_grid: float,
    y_grid: float,
    ref: str,
    value: str | None = None,
    rotation: int = 0,
    mirror: str = "none",
    properties: dict[str, str] | None = None,
    show_ref: bool | None = None,
) -> dict[str, Any]:
    if rotation not in _ROTATIONS:
        raise ValueError("rotation must be one of 0, 90, 180, 270")
    m_key = (mirror or "none").strip().lower()
    if m_key not in _MIRRORS:
        raise ValueError("mirror must be 'none', 'x', 'y', or 'xy'")

    half = GRID // 2
    origin = [round(x_grid * GRID / half) * half, round(y_grid * GRID / half) * half]

    is_unannotated_by_default = not meta["prefix"] or dev_name.startswith("$I")
    if show_ref is None:
        visible_ref = "" if is_unannotated_by_default else (ref or _next_auto_ref(sheet, meta["prefix"]))
    elif show_ref:
        visible_ref = ref or _next_auto_ref(sheet, meta["prefix"])
    else:
        visible_ref = ""

    if visible_ref:
        used = {o["labels"][0]["text"].upper() for o in sheet.components() if o["labels"][0]["text"]}
        if visible_ref.upper() in used:
            raise dsn.DsnError(f"Component reference {visible_ref!r} is already used on the sheet.")

    if value is not None:
        val_text = str(value)
    elif is_unannotated_by_default and not meta["default_value"]:
        val_text = ""
    else:
        val_text = meta["default_value"] or dev_name

    props_text = meta["props_text"]
    if properties:
        for k, v in properties.items():
            ks, vs = str(k).strip(), proteus_property_value(str(v))
            if any(c in ks + vs for c in "{}\n\r") or "=" in ks or not ks:
                raise dsn.DsnError(f"Invalid property key/value: {ks}={vs}")
            pat = re.compile(r"\{" + re.escape(ks) + r"=[^}]*\}")
            entry = f"{{{ks}={vs}}}"
            if pat.search(props_text):
                props_text = pat.sub(lambda m: entry, props_text, count=1)
            else:
                props_text = props_text.rstrip("\n") + ("\n" if props_text.strip() else "") + entry + "\n"

    props_bytes = props_text.encode("latin-1")
    kind = 8 if meta["is_active"] else 0
    # 8.6 header: 4 zero bytes, flags (0x10 = reference hidden), 4 zero bytes; Proteus 8.4 has no last field.
    pin_hdr = bytes.fromhex("000000000000000000" if visible_ref else "000000001000000000")
    pin_hdr = pin_hdr[:dsn.pin_header_size(dsn.file_version(sheet.data))]
    tf = struct.pack("<hH", _ROTATIONS[rotation], _MIRRORS[m_key])
    ident = sch._next_identity(sheet)

    comp = {
        "type": "component",
        "start": None,
        "kind": kind,
        "labels": [
            {"text": visible_ref, "xy": [origin[0], origin[1] + 2 * GRID], "transform": bytes(6), "style": STYLE_ID},
            {"text": val_text, "xy": [origin[0], origin[1] - 2 * GRID], "transform": bytes.fromhex("000002000000"), "style": STYLE_VAL},
            {"text": dev_name, "xy": [origin[0], origin[1] - 3 * GRID], "transform": bytes.fromhex("000002000000"), "style": STYLE_SUB},
            {"text": "", "xy": [origin[0], origin[1] - 3 * GRID], "transform": bytes.fromhex("000000000400"), "style": STYLE_PRP},
        ],
        "props_n": len(props_bytes),
        "props": props_bytes,
        "props_inline": False,
        "device": dev_name,
        "origin": origin,
        "transform": tf,
        "identity": ident,
        "pin_header": pin_hdr,
        "pointers": [0] * meta["pin_count"],
    }
    dsn.place_props(comp, props_bytes, dsn.file_version(sheet.data))

    # Position ref/value labels neatly clear of the component's visual body
    try:
        dev_up = dev_name.upper()
        ps = [p["xy"] for p in devices.pins(sheet, comp) if not p["hidden"]]
        if "ARDUINO" in dev_up and rotation == 0:
            comp["labels"][0]["xy"] = [origin[0] - round(9.4 * GRID), origin[1] + round(14.0 * GRID)]
            comp["labels"][1]["xy"] = [origin[0] - round(9.4 * GRID), origin[1] - round(11.6 * GRID)]
            comp["labels"][2]["xy"] = [origin[0] - round(9.4 * GRID), origin[1] - round(12.6 * GRID)]
            comp["labels"][3]["xy"] = list(comp["labels"][2]["xy"])
        elif ("LM016" in dev_up or "LM044" in dev_up or "LCD" in dev_up) and rotation == 0:
            comp["labels"][0]["xy"] = [origin[0] - round(10.0 * GRID), origin[1] + round(6.5 * GRID)]
            comp["labels"][0]["transform"] = bytes.fromhex("000002000000")
            comp["labels"][1]["xy"] = [origin[0] - round(10.0 * GRID), origin[1] + round(5.0 * GRID)]
            comp["labels"][2]["xy"] = [origin[0] - round(10.0 * GRID), origin[1] + round(4.0 * GRID)]
            comp["labels"][3]["xy"] = list(comp["labels"][2]["xy"])
        elif dev_up.startswith("POT") and rotation == 0:
            comp["labels"][0]["xy"] = [origin[0] + round(1.1 * GRID), origin[1] + round(3.1 * GRID)]
            comp["labels"][1]["xy"] = [origin[0] + round(1.1 * GRID), origin[1] - round(3.1 * GRID)]
            comp["labels"][2]["xy"] = [origin[0] + round(1.1 * GRID), origin[1] - round(4.1 * GRID)]
            comp["labels"][3]["xy"] = list(comp["labels"][2]["xy"])
        elif ps:
            min_x = min(x for x, _ in ps)
            max_x = max(x for x, _ in ps)
            min_y = min(y for _, y in ps)
            max_y = max(y for _, y in ps)
            h_off = GRID * 15 // 100
            if rotation in (90, 270) and (max_x - min_x) <= 2 * GRID:
                lx = max_x + GRID + h_off
                comp["labels"][0]["xy"] = [lx, origin[1] + GRID]
                comp["labels"][1]["xy"] = [lx, origin[1] - GRID // 2]
            else:
                lx = min_x + GRID
                comp["labels"][0]["xy"] = [lx, max_y + GRID + h_off]
                comp["labels"][1]["xy"] = [lx, min_y - GRID - h_off]
            comp["labels"][2]["xy"] = [comp["labels"][1]["xy"][0], comp["labels"][1]["xy"][1] - GRID]
            comp["labels"][3]["xy"] = list(comp["labels"][2]["xy"])
    except DsnError:
        pass

    return comp


def place_component(
    project: str | Path,
    device: str,
    x: float,
    y: float,
    ref: str = "",
    value: str | None = None,
    rotation: int = 0,
    mirror: str = "none",
    properties: dict[str, str] | None = None,
    library: str = "",
    show_ref: bool | None = None,
    check_collision: bool = True,
) -> dict[str, Any]:
    """Auto-embed `device` from installed Proteus libraries and place it at (x, y) grid coordinates."""
    idx = get_index()
    entry = idx.resolve(device, library)
    blob = idx.read_blob(entry)
    meta = idx.parse_metadata(entry, blob)

    # Ensure embedded in ROOT.DSN
    files = pdsprj.entries(project)
    updated_dsn, newly_embedded = embed_device_bytes(files["ROOT.DSN"], entry.name, entry.timestamp, blob)
    if newly_embedded:
        pdsprj.replace(project, {"ROOT.DSN": updated_dsn})

    sheet = sch.load(project)
    comp = _build_component_record(
        sheet,
        entry.name,
        meta,
        x_grid=x,
        y_grid=y,
        ref=ref,
        value=value,
        rotation=rotation,
        mirror=mirror,
        properties=properties,
        show_ref=show_ref,
    )
    if check_collision:
        sch._placement_check(sheet, comp)
    sheet.objects.append(comp)
    sheet.reschedule()
    sch.save(project, sheet)

    netlist_name = sheet.name_of(comp)
    pin_list = [
        {
            "name": p["name"],
            "number": p["number"],
            "grid": [round(p["xy"][0] / GRID, 3), round(p["xy"][1] / GRID, 3)],
        }
        for p in devices.pins(sheet, comp)
        if not p["hidden"]
    ]
    out: dict[str, Any] = {
        "ref": netlist_name,
        "visible_ref": comp["labels"][0]["text"],
        "device": entry.name,
        "library": entry.library,
        "newly_embedded": newly_embedded,
        "value": comp["labels"][1]["text"],
        "grid": [round(comp["origin"][0] / GRID, 3), round(comp["origin"][1] / GRID, 3)],
        "pins": pin_list,
    }
    if sch._outside_sheet(sheet, comp):
        out["warning"] = "Component extends outside the sheet border (-50..+50, -35..+35)."
    return out


def connect_with_row(project: str | Path, a: str, b: str, via_y_grid: float) -> dict[str, Any]:
    """Connect two unconnected pins via a specific horizontal row y (in grid units)."""
    sheet = sch.load(project)
    ca, pa = devices.find_pin(sheet, *a.split(".", 1))
    cb, pb = devices.find_pin(sheet, *b.split(".", 1))
    if pa["connected"] or pb["connected"]:
        raise dsn.DsnError("connect_with_row requires two unconnected pins; use tap for an existing net.")
    points = sch._route_pins(pa, pb, via_y=round(via_y_grid * GRID))
    sch._check_clear(sheet, points, [pa["xy"], pb["xy"]])
    order = {id(o): i for i, o in enumerate(sheet.objects)}
    if (order[id(ca)], pa["slot"]) > (order[id(cb)], pb["slot"]):
        points = points[::-1]
    key = sheet.new_key()
    ca["pointers"][pa["slot"]] = key
    cb["pointers"][pb["slot"]] = key
    sheet.objects.append({
        "type": "wire",
        "start": key,
        "flags": 0,
        "style": sch._wire_style(sheet, 0),
        "labels": [],
        "points": points,
    })
    sheet.reschedule()
    sch.save(project, sheet)
    return {
        "connected": [a, b],
        "points_grid": [[round(p[0] / GRID, 3), round(p[1] / GRID, 3)] for p in points],
    }


def _add_instrument_obj(sheet: dsn.Sheet, origin: list[int], *, name: str, code: str, props: str = "", mirror: int = 0) -> dict:
    probe = code == "$VPROBE"
    prefix = "P" if probe else "M"
    label_side = 1 if probe or mirror else -1
    identity = sch._next_identity(sheet)
    used = {o["id"] for o in sheet.objects if o["type"] == "instrument"}
    serial = identity
    while f"{prefix}{serial:08X}" in used:
        serial += 1
    transform = bytes.fromhex("000000000800" if label_side == 1 else "000001000800")
    label_style = PROBE_STYLE if probe else sch._GEN_STYLE[0]
    label_offset = 508000 if probe else 457200
    hold: dict[str, Any] = {
        "type": "instrument",
        "id": f"{prefix}{serial:08X}",
        "device": code,
        "kind": 48 if probe else 59,
        "u16": identity,
        "origin": origin,
        "transform": struct.pack("<hH", 0, mirror),
        "labels": [
            {
                "text": name,
                "xy": [origin[0] + label_side * label_offset, origin[1] + 381000],
                "transform": transform,
                "style": label_style,
            },
            {
                "text": "",
                "xy": [origin[0] + label_side * label_offset, origin[1] + 254000],
                "transform": transform[:-2] + b"\x04\x00",
                "style": sch._GEN_STYLE[1],
            },
        ],
        "props_n": len(props),
        "props": props.encode("ascii"),
        "props_inline": False,
        "flags": 256,
        "pointers": [0],
        "tail": bytes(4),
    }
    if not probe:
        hold.update(tail_c=0, blob_n=4, blob=b"")
    sheet.objects.append(hold)
    return hold


def add_pwl_generator(
    project: str | Path,
    pin: str,
    name: str,
    points: list[list[float]],
    distance_grid: int = 3,
) -> dict[str, Any]:
    if len(points) < 2 or points[0][0] != 0 or any(a[0] >= b[0] for a, b in zip(points, points[1:])):
        raise ValueError("PWL generator requires >=2 [time, volts] pairs with increasing times starting at 0.")
    sheet = sch.load(project)
    part, port = devices.find_pin(sheet, *pin.split(".", 1))
    direction, vertical = port["out"]
    if vertical:
        raise ValueError("PWL generator requires a horizontal pin.")
    x, y = port["xy"]
    origin = [x + round(distance_grid * GRID) * direction, y]
    time_strings = [f"{t:.12f}".rstrip("0").rstrip(".") for t, _ in points]
    props = "".join(f"{{V({t})={v:g}}}\n" for t, (_, v) in zip(time_strings, points))
    props += "{MANUALEDITS=TRUE}\n{HIDDENPROPS=TRUE}\n"
    sch._check_clear(sheet, [port["xy"], origin], [port["xy"]])
    gen = _add_instrument_obj(sheet, origin, name=name, code="$PWLINGEN", props=props, mirror=int(direction > 0))
    key = sheet.new_key()
    part["pointers"][port["slot"]] = key
    gen["pointers"][0] = key
    sheet.objects.append({
        "type": "wire",
        "start": key,
        "flags": 0,
        "style": sch._wire_style(sheet, 0),
        "labels": [],
        "points": [port["xy"], origin],
    })
    sheet.reschedule()
    sch.save(project, sheet)
    return {"pin": pin, "generator": name, "grid": [origin[0] / GRID, origin[1] / GRID]}


def add_voltage_probe(
    project: str | Path,
    target: str,
    name: str,
    at_grid: list[float],
    position_grid: list[float],
) -> dict[str, Any]:
    sheet = sch.load(project)
    at, position = _grid_pt(at_grid), _grid_pt(position_grid)
    if position[1] != at[1] or position[0] <= at[0]:
        raise ValueError("Voltage probe position must be strictly to the right of `at` on the same row.")
    candidates = [
        w for w in sch._target_wires(sheet, target)
        if at not in (w["points"][0], w["points"][-1])
        and any(sch._on_segment(at, a, b) for a, b in zip(w["points"], w["points"][1:]))
    ]
    if len(candidates) != 1:
        raise ValueError("Probe tap point `at` must lie on the interior of a single wire segment of `target`.")
    sch._check_clear(sheet, [at, position], [at])
    first, second = sch._split_wire(sheet, candidates[0], at)
    junction = {"type": "junction", "origin": at, "pointers": [first, second, 0, 0]}
    sheet.objects.append(junction)
    meter = _add_instrument_obj(sheet, position, name=name, code="$VPROBE")
    key = sheet.new_key()
    junction["pointers"][2] = key
    meter["pointers"][0] = key
    sheet.objects.append({
        "type": "wire",
        "start": key,
        "flags": 0,
        "style": sch._wire_style(sheet, 0),
        "labels": [],
        "points": [at, position],
    })
    sheet.reschedule()
    sch.save(project, sheet)
    return {"probe": name, "target": target, "at_grid": at_grid, "position_grid": position_grid}


def _rewrite_addr(addr: str, alias_map: dict[str, str]) -> str:
    if "." not in addr:
        return alias_map.get(addr.upper(), addr)
    ref, pin = addr.split(".", 1)
    real_ref = alias_map.get(ref.upper(), ref)
    return f"{real_ref}.{pin}"


def build_schematic(
    dest: str | Path,
    components: list[dict[str, Any]] | None = None,
    connections: list[dict[str, Any]] | None = None,
    nets: list[dict[str, Any]] | None = None,
    terminals: list[dict[str, Any]] | None = None,
    labels: list[dict[str, Any]] | None = None,
    generators: list[dict[str, Any]] | None = None,
    pwl_generators: list[dict[str, Any]] | None = None,
    probes: list[dict[str, Any]] | None = None,
    rails: list[dict[str, Any]] | None = None,
    source: str | Path | None = None,
    overwrite: bool = False,
    allow_terminal_fallback: bool = True,
) -> dict[str, Any]:
    """Declaratively construct a complete, verified Proteus 8.6 .pdsprj in one atomic operation."""
    dst = Path(dest).resolve()
    if dst.suffix.lower() != ".pdsprj":
        raise ValueError("Destination must end with .pdsprj")
    if dst.exists() and not overwrite:
        raise FileExistsError(f"Project already exists: {dst} (pass overwrite=True to overwrite)")
    dst.parent.mkdir(parents=True, exist_ok=True)

    src_path = Path(source).resolve() if source else blank_template()
    if not src_path.exists():
        raise FileNotFoundError(f"Source project/template not found: {src_path}")

    alias_map: dict[str, str] = {}
    placed_report: list[dict[str, Any]] = []
    wiring_report: list[dict[str, Any]] = []
    fallback_notes: list[str] = []

    with tempfile.TemporaryDirectory(prefix="proteus-build-", dir=dst.parent) as tmp:
        staging = Path(tmp) / dst.name
        shutil.copyfile(src_path, staging)

        if rails:
            set_rails(staging, rails)

        # 1. Embed & place all components
        for spec in components or []:
            user_ref = str(spec.get("ref", "")).strip()
            res = place_component(
                staging,
                device=str(spec["device"]),
                x=float(spec["x"]),
                y=float(spec["y"]),
                ref=user_ref,
                value=spec.get("value"),
                rotation=int(spec.get("rotation", 0)),
                mirror=str(spec.get("mirror", "none")),
                properties=spec.get("properties"),
                library=str(spec.get("library", "")),
                show_ref=spec.get("show_ref"),
                check_collision=bool(spec.get("check_collision", True)),
            )
            if user_ref:
                alias_map[user_ref.upper()] = res["ref"]
            placed_report.append(res)

        # 2. Point-to-point connections and explicit taps
        for conn in connections or []:
            if "tap" in conn:
                pin_addr = _rewrite_addr(str(conn["pin"]), alias_map)
                target_addr = _rewrite_addr(str(conn["tap"]), alias_map)
                at_g = conn.get("at")
                try:
                    r = sch.tap(staging, pin_addr, target_addr, at_grid=at_g)
                    wiring_report.append({"kind": "tap", **r})
                except dsn.DsnError as e:
                    if allow_terminal_fallback and conn.get("net"):
                        net_name = str(conn["net"])
                        r1 = sch.add_terminal(staging, pin_addr, net_name)
                        try:
                            sch.add_wire_label(staging, target_addr, net_name)
                        except dsn.DsnError:
                            pass
                        fallback_notes.append(f"Used net label/terminal {net_name} for {pin_addr} -> {target_addr}: {e}")
                        wiring_report.append({"kind": "terminal_fallback", **r1})
                    else:
                        raise
            else:
                a_addr = _rewrite_addr(str(conn["from"]), alias_map)
                b_addr = _rewrite_addr(str(conn["to"]), alias_map)
                via_x = conn.get("via_x")
                via_y = conn.get("via_y")
                try:
                    if via_y is not None:
                        r = connect_with_row(staging, a_addr, b_addr, float(via_y))
                    else:
                        r = sch.connect(staging, a_addr, b_addr, via_x_grid=float(via_x) if via_x is not None else None)
                    wiring_report.append({"kind": "connect", **r})
                except dsn.DsnError as e:
                    if allow_terminal_fallback and conn.get("net"):
                        net_name = str(conn["net"])
                        r1 = sch.add_terminal(staging, a_addr, net_name)
                        r2 = sch.add_terminal(staging, b_addr, net_name)
                        fallback_notes.append(f"Used net terminals {net_name} for {a_addr} <-> {b_addr}: {e}")
                        wiring_report.append({"kind": "terminal_fallback", "net": net_name, "ends": [r1, r2]})
                    else:
                        raise

        # 3. Multi-pin named nets (auto connect + tap, with optional clean terminal fallback!)
        for net_idx, net_spec in enumerate(nets or []):
            net_name = str(net_spec.get("name", f"NET_{net_idx + 1}")).strip()
            raw_pins = [str(p) for p in net_spec.get("pins", [])]
            mode = str(net_spec.get("mode", "wire")).strip().lower()
            dist = int(net_spec.get("distance", 2))
            if not raw_pins:
                continue
            resolved_pins = [_rewrite_addr(p, alias_map) for p in raw_pins]
            if mode == "terminal" or net_name.upper() in ("GND", "POWER", "VCC", "VDD") and mode != "wire_force":
                # Power/ground nets or explicit terminal nets: attach matching terminals cleanly!
                if mode == "terminal":
                    for p in resolved_pins:
                        r = sch.add_terminal(staging, p, net_name, distance_grid=dist)
                        wiring_report.append({"kind": "net_terminal", **r})
                    continue

            if len(resolved_pins) == 1:
                r = sch.add_terminal(staging, resolved_pins[0], net_name, distance_grid=dist)
                wiring_report.append({"kind": "net_terminal", **r})
                continue

            anchor = resolved_pins[0]
            wire_labeled = False
            # Connect anchor -> second pin first (respecting optional via_x / via_y!)
            try:
                if net_spec.get("via_y") is not None:
                    r = connect_with_row(staging, anchor, resolved_pins[1], float(net_spec["via_y"]))
                elif net_spec.get("via_x") is not None:
                    r = sch.connect(staging, anchor, resolved_pins[1], via_x_grid=float(net_spec["via_x"]))
                else:
                    r = sch.connect(staging, anchor, resolved_pins[1])
                wiring_report.append({"kind": "net_wire", "net": net_name, **r})
                linked_anchor = anchor
            except dsn.DsnError as e:
                if not allow_terminal_fallback:
                    raise
                r1 = sch.add_terminal(staging, anchor, net_name, distance_grid=dist)
                r2 = sch.add_terminal(staging, resolved_pins[1], net_name, distance_grid=dist)
                fallback_notes.append(f"Net {net_name}: routed via terminals for {anchor}, {resolved_pins[1]} ({e})")
                wiring_report.append({"kind": "net_terminal_fallback", "net": net_name, "ends": [r1, r2]})
                wire_labeled = True
                linked_anchor = None

            # Tap remaining pins onto the net
            for extra_pin in resolved_pins[2:]:
                if linked_anchor is None:
                    r = sch.add_terminal(staging, extra_pin, net_name, distance_grid=dist)
                    wiring_report.append({"kind": "net_terminal_fallback", "net": net_name, **r})
                    continue
                try:
                    r = sch.tap(staging, extra_pin, linked_anchor)
                    wiring_report.append({"kind": "net_tap", "net": net_name, **r})
                except dsn.DsnError as e:
                    if not allow_terminal_fallback:
                        raise
                    if not wire_labeled:
                        try:
                            sch.add_wire_label(staging, linked_anchor, net_name)
                        except dsn.DsnError:
                            pass
                        wire_labeled = True
                    r = sch.add_terminal(staging, extra_pin, net_name, distance_grid=dist)
                    fallback_notes.append(f"Net {net_name}: tapped {extra_pin} via terminal ({e})")
                    wiring_report.append({"kind": "net_terminal_fallback", "net": net_name, **r})

            # Optional explicit label on the wired net
            if net_spec.get("label") and linked_anchor and not wire_labeled:
                try:
                    r = sch.add_wire_label(staging, linked_anchor, net_name)
                    wiring_report.append({"kind": "net_label", **r})
                except dsn.DsnError:
                    pass

        # 4. Terminals (GND, POWER, +5V, named nets)
        for term in terminals or []:
            pin_addr = _rewrite_addr(str(term["pin"]), alias_map)
            r = sch.add_terminal(
                staging,
                pin_addr,
                str(term["net"]),
                distance_grid=int(term.get("distance", 2)),
            )
            wiring_report.append({"kind": "terminal", **r})

        # 5. Wire labels
        for lab in labels or []:
            target_addr = _rewrite_addr(str(lab["target"]), alias_map)
            r = sch.add_wire_label(staging, target_addr, str(lab["name"]), at_grid=lab.get("at"))
            wiring_report.append({"kind": "label", **r})

        # 6. Clock generators
        for gen in generators or []:
            pin_addr = _rewrite_addr(str(gen["pin"]), alias_map)
            r = sch.add_generator(
                staging,
                pin_addr,
                float(gen["frequency_hz"]),
                name=gen.get("name"),
                distance_grid=int(gen.get("distance", 3)),
            )
            wiring_report.append({"kind": "generator", **r})

        # 7. PWL generators
        for pwl in pwl_generators or []:
            pin_addr = _rewrite_addr(str(pwl["pin"]), alias_map)
            r = add_pwl_generator(
                staging,
                pin_addr,
                str(pwl["name"]),
                pwl["points"],
                distance_grid=int(pwl.get("distance", 3)),
            )
            wiring_report.append({"kind": "pwl", **r})

        # 8. Voltage probes
        for prb in probes or []:
            target_addr = _rewrite_addr(str(prb["target"]), alias_map)
            r = add_voltage_probe(
                staging,
                target_addr,
                str(prb["name"]),
                prb["at"],
                prb["position"],
            )
            wiring_report.append({"kind": "probe", **r})

        # Final round-trip validation
        final_dsn = pdsprj.entries(staging)["ROOT.DSN"]
        dsn.parse(final_dsn)
        checks = sch.check(staging)
        parts_final = sch.components(staging, with_pins=True)

        if dst.exists():
            dst.unlink()
        shutil.move(str(staging), str(dst))

    return {
        "project": str(dst),
        "aliases": alias_map,
        "components_placed": len(placed_report),
        "wiring_actions": len(wiring_report),
        "fallback_notes": fallback_notes,
        "components": parts_final,
        "checks": checks,
    }


def inspect_project(project: str | Path) -> dict[str, Any]:
    """Comprehensive offline inspection of any Proteus 8.x .pdsprj schematic."""
    p = Path(project).resolve()
    files = pdsprj.entries(p)
    sheet = dsn.parse(files["ROOT.DSN"])
    w, h = sheet.size()
    embedded = list_embedded_devices(p)
    comps = sch.components(p, with_pins=True)
    labs = sch.labels(p)
    gens = sch.generators(p)
    chk = sch.check(p)
    rails = files.get("SCRIPTS/PWRRAILS.DAT", b"").decode("ascii", errors="replace").strip()

    counts: dict[str, int] = {}
    for o in sheet.objects:
        counts[o["type"]] = counts.get(o["type"], 0) + 1

    return {
        "project": str(p),
        "archive_entries": sorted(files.keys()),
        "sheet_grid_bounds": {"x": [-w / 2 / GRID, w / 2 / GRID], "y": [-h / 2 / GRID, h / 2 / GRID]},
        "object_counts": counts,
        "embedded_devices": [d for d in embedded if not d.startswith("$I")],
        "embedded_instruments": [d for d in embedded if d.startswith("$I")],
        "power_rails": rails,
        "components": comps,
        "labels_and_terminals": labs,
        "generators": gens,
        "checks": chk,
    }
