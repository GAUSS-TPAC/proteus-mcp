"""Proteus 8.6 Professional MCP Server — Direct .pdsprj Schematic Builder, Arduino Compiler & Live GUI Controller."""
from __future__ import annotations

from pathlib import Path
import sys
from typing import Any

# Ensure local package imports work regardless of CWD
_ROOT = Path(__file__).resolve().parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

try:
    from mcp.server.mcpserver import MCPServer as FastMCP
except ImportError:
    from mcp.server.fastmcp import FastMCP

import arduino as ard
import builder as bld
import env as penv
import gui
from lib_index import DEVICE_ALIASES, get_index
import preview
from proteus_lib import schematic as sch

mcp = FastMCP("proteus")


# ---------------------------------------------------------------------------
# 1. Environment & Library Discovery
# ---------------------------------------------------------------------------

@mcp.tool()
def proteus_info() -> dict[str, Any]:
    """Return installed Proteus 8 path, library index stats, Arduino CLI status, and open Proteus windows."""
    home = penv.find_proteus_home()
    pds_exe = home / "BIN" / "PDS.EXE"
    idx = get_index()
    cli_exe, data_dir = penv.find_arduino_cli()
    return {
        "proteus_home": str(home),
        "pds_exe": str(pds_exe),
        "installed": pds_exe.exists(),
        "blank_template": str(penv.blank_template()),
        "file_version": penv.installed_file_version(),
        "library_stats": idx.stats(),
        "device_aliases": DEVICE_ALIASES,
        "arduino_cli": str(cli_exe) if cli_exe else None,
        "arduino_data_dir": str(data_dir) if data_dir else None,
        "open_windows": gui.list_proteus_windows(),
    }


@mcp.tool()
def proteus_search_library(query: str, library: str = "", limit: int = 25) -> dict[str, Any]:
    """Search installed Proteus .LIB device libraries (e.g. 'ARDUINO', 'LM016L', 'POT-HG', 'BUTTON', 'RES', 'OSCILLOSCOPE')."""
    idx = get_index()
    entries = idx.search_entries(query, library=library, limit=max(1, min(limit, 80)))
    results = []
    for e in entries:
        try:
            meta = idx.parse_metadata(e)
            results.append({
                "device": e.name,
                "library": e.library,
                "pin_count": meta["pin_count"],
                "prefix": meta["prefix"],
                "default_value": meta["default_value"],
                "is_active": meta["is_active"],
                "category": meta["category"],
                "description": meta["description"],
            })
        except Exception:
            results.append({"device": e.name, "library": e.library})
    return {
        "query": query,
        "library_filter": library,
        "count": len(results),
        "results": results,
    }


@mcp.tool()
def proteus_device_info(device: str, library: str = "") -> dict[str, Any]:
    """Inspect a Proteus library device BEFORE placing: exact pin names, pin numbers, sides, relative grid offsets, bbox, and properties."""
    idx = get_index()
    entry = idx.resolve(device, library)
    meta = idx.parse_metadata(entry)
    meta.pop("props_text", None)
    return meta


# ---------------------------------------------------------------------------
# 2. Direct Schematic Creation, Declarative Builder & Inspection
# ---------------------------------------------------------------------------

@mcp.tool()
def proteus_create_project(
    dest: str,
    overwrite: bool = False,
    rails: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Create a brand-new blank Proteus 8.6 .pdsprj project on disk (sheet grid x: -50..+50, y: -35..+35)."""
    return bld.create_project(dest, overwrite=overwrite, rails=rails)


@mcp.tool()
def proteus_build_schematic(
    dest: str,
    components: list[dict[str, Any]] | None = None,
    connections: list[dict[str, Any]] | None = None,
    nets: list[dict[str, Any]] | None = None,
    terminals: list[dict[str, Any]] | None = None,
    labels: list[dict[str, Any]] | None = None,
    generators: list[dict[str, Any]] | None = None,
    pwl_generators: list[dict[str, Any]] | None = None,
    probes: list[dict[str, Any]] | None = None,
    rails: list[dict[str, Any]] | None = None,
    source: str = "",
    overwrite: bool = False,
    allow_terminal_fallback: bool = True,
) -> dict[str, Any]:
    """Build a complete Proteus 8.6 .pdsprj schematic in ONE atomic call directly from installed .LIB devices!

    Sheet coordinates are in 0.1-inch grid units: x in [-50, +50], y in [-35, +35] (y increases UPWARD).
    - components: list of {"device": "ARDUINO UNO"|"LM016L"|"POT-HG"|"RES"|"BUTTON"|"OSCILLOSCOPE"|"VIRTUAL TERMINAL"|...,
        "x": float, "y": float, "ref": "ARD1", "value": "10k", "rotation": 0|90|180|270, "mirror": "none"|"x"|"y",
        "properties": {"PROGRAM": "C:\\...\\fw.hex"}, "library": "", "show_ref": optional bool}
      Note: For unannotated devices (BUTTON, $IOSCILLOSCOPE, $IVIRTUAL TERMINAL), you can still give a friendly "ref"
      (e.g. "OSC1", "VT1", "SW1") to address their pins cleanly in connections/nets while keeping native Proteus appearance.
    - connections: list of {"from": "REF.PIN", "to": "REF.PIN", "via_x": opt, "via_y": opt, "net": opt fallback name}
      or {"pin": "REF.PIN", "tap": "WIRED_REF.PIN", "at": opt [x, y], "net": opt fallback name}
    - nets: list of {"name": "NET_NAME", "pins": ["REF1.P1", "REF2.P2", ...], "mode": "wire"|"terminal", "distance": 2, "label": false}
    - terminals: list of {"pin": "REF.PIN", "net": "GND"|"POWER"|"VCC"|"+5V"|"MY_NET", "distance": 2}
    - labels: list of {"target": "REF.PIN", "name": "SIG", "at": opt [x, y]}
    - generators: list of {"pin": "REF.PIN", "frequency_hz": 1000, "name": "CLK", "distance": 3}
    - pwl_generators: list of {"pin": "REF.PIN", "name": "VIN", "points": [[0,0],[0.001,5]], "distance": 3}
    - probes: list of {"target": "REF.PIN", "name": "VOUT", "at": [x,y], "position": [x2,y]}
    - rails: list of {"name": "VCC", "volts": 5}
    """
    return bld.build_schematic(
        dest=dest,
        components=components,
        connections=connections,
        nets=nets,
        terminals=terminals,
        labels=labels,
        generators=generators,
        pwl_generators=pwl_generators,
        probes=probes,
        rails=rails,
        source=source.strip() or None,
        overwrite=overwrite,
        allow_terminal_fallback=allow_terminal_fallback,
    )


@mcp.tool()
def proteus_inspect_project(project: str) -> dict[str, Any]:
    """Inspect an existing .pdsprj project: components, pins, grid positions, properties (incl. HEX PROGRAM), nets, and checks."""
    return bld.inspect_project(project)


@mcp.tool()
def proteus_render_preview(
    project: str,
    out_path: str = "",
    show_grid: bool = True,
    scale: int = 18,
) -> dict[str, Any]:
    """Render an instant offline PNG visual preview of a .pdsprj schematic (no open Proteus window needed)."""
    return preview.render_preview(project, out_path=out_path, show_grid=show_grid, scale=scale)


# ---------------------------------------------------------------------------
# 3. Surgical Schematic Editing
# ---------------------------------------------------------------------------

@mcp.tool()
def proteus_place_component(
    project: str,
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
) -> dict[str, Any]:
    """Auto-embed a device from installed .LIB files and place it onto an existing .pdsprj at grid (x, y)."""
    return bld.place_component(
        project=project,
        device=device,
        x=x,
        y=y,
        ref=ref,
        value=value,
        rotation=rotation,
        mirror=mirror,
        properties=properties,
        library=library,
        show_ref=show_ref,
    )


@mcp.tool()
def proteus_move_component(project: str, ref: str, x: float, y: float) -> dict[str, Any]:
    """Move a placed component to new grid coordinates (x, y), automatically dragging/rerouting its wires."""
    return sch.move_part(project, ref, x, y)


@mcp.tool()
def proteus_delete_component(project: str, ref: str) -> dict[str, Any]:
    """Delete a component (or generator) and tidy all attached wires, terminals, and junctions."""
    return sch.delete_part(project, ref)


@mcp.tool()
def proteus_set_component(
    project: str,
    ref: str,
    value: str | None = None,
    properties: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Update a component's displayed value (e.g. '10k', '1000') and/or properties (e.g. {'PROGRAM': 'C:\\...\\Master.hex', 'BAUDRATE': '9600'})."""
    res: dict[str, Any] = {"ref": ref}
    if value is not None:
        res["value_result"] = sch.set_value(project, ref, value)
    if properties:
        last = None
        for k, v in properties.items():
            last = sch.set_property(project, ref, str(k), penv.proteus_property_value(str(v)))
        res["properties_result"] = last
    return res


@mcp.tool()
def proteus_connect(
    project: str,
    a: str,
    b: str,
    via_x: float | None = None,
    via_y: float | None = None,
) -> dict[str, Any]:
    """Auto-route an orthogonal wire between two pins ('REF.PIN', e.g. 'ARD1.13' to 'R1.1')."""
    if via_y is not None:
        return bld.connect_with_row(project, a, b, via_y)
    return sch.connect(project, a, b, via_x_grid=via_x)


@mcp.tool()
def proteus_tap(
    project: str,
    pin: str,
    target: str,
    at: list[float] | None = None,
) -> dict[str, Any]:
    """Tap an unconnected pin ('REF.PIN') onto an existing wired net ('WIRED_REF.PIN' or net label) with a junction dot."""
    return sch.tap(project, pin, target, at_grid=at)


@mcp.tool()
def proteus_add_terminal(project: str, pin: str, net: str, distance: int = 2) -> dict[str, Any]:
    """Attach a terminal ('GND', 'POWER', 'VCC', '+5V', or any signal net name) to an unconnected pin ('REF.PIN')."""
    return sch.add_terminal(project, pin, net, distance_grid=distance)


@mcp.tool()
def proteus_add_wire_label(
    project: str,
    target: str,
    name: str,
    at: list[float] | None = None,
) -> dict[str, Any]:
    """Put a signal name label on an existing wire (by 'REF.PIN' or net name)."""
    return sch.add_wire_label(project, target, name, at_grid=at)


@mcp.tool()
def proteus_delete_wire(project: str, pin: str = "", at: list[float] | None = None) -> dict[str, Any]:
    """Delete a wire attached to `pin` ('REF.PIN') or passing through grid coordinate `at` ([x, y])."""
    return sch.delete_wire(project, pin=pin.strip() or None, at_grid=at)


@mcp.tool()
def proteus_add_generator(
    project: str,
    pin: str,
    frequency_hz: float,
    name: str = "",
    distance: int = 3,
) -> dict[str, Any]:
    """Attach a digital clock generator ($DCLOCK0) to an unconnected horizontal pin."""
    return sch.add_generator(project, pin, frequency_hz, name=name.strip() or None, distance_grid=distance)


@mcp.tool()
def proteus_add_pwl(
    project: str,
    pin: str,
    name: str,
    points: list[list[float]],
    distance: int = 3,
) -> dict[str, Any]:
    """Attach a piecewise-linear voltage generator ($PWLINGEN) with [[time_sec, volts], ...] points."""
    return bld.add_pwl_generator(project, pin, name, points, distance_grid=distance)


@mcp.tool()
def proteus_add_probe(
    project: str,
    target: str,
    name: str,
    at: list[float],
    position: list[float],
) -> dict[str, Any]:
    """Add a voltage probe ($VPROBE) tapped at `at` ([x, y]) on `target` net and placed at `position` ([x2, y])."""
    return bld.add_voltage_probe(project, target, name, at, position)


@mcp.tool()
def proteus_set_rails(project: str, rails: list[dict[str, Any]]) -> dict[str, Any]:
    """Configure power rail voltages (SCRIPTS/PWRRAILS.DAT), e.g. [{'name': 'VCC', 'volts': 5}]."""
    return bld.set_rails(project, rails)


@mcp.tool()
def proteus_backup(path: str) -> dict[str, Any]:
    """Create a timestamped backup copy of a .pdsprj file in a `_backup` subfolder."""
    return gui.backup_pdsprj(path)


# ---------------------------------------------------------------------------
# 4. Arduino Firmware Compilation (.ino -> .hex)
# ---------------------------------------------------------------------------

@mcp.tool()
def proteus_compile_arduino(
    sketch_path: str = "",
    code: str = "",
    sketch_name: str = "firmware",
    out_dir: str = "",
    fqbn: str = "arduino:avr:uno",
) -> dict[str, Any]:
    """Compile an Arduino .ino file or inline C++ sketch to a Proteus-ready .hex file using local arduino-cli."""
    return ard.compile_sketch(
        sketch_path=sketch_path,
        code=code,
        sketch_name=sketch_name,
        out_dir=out_dir,
        fqbn=fqbn,
    )


# ---------------------------------------------------------------------------
# 5. Live Proteus 8.6 Launch, Simulation & GUI Control
# ---------------------------------------------------------------------------

@mcp.tool()
def proteus_launch(project: str = "", wait_ready: bool = True) -> dict[str, Any]:
    """Launch Proteus 8 (PDS.EXE) in the desktop session, optionally opening a .pdsprj file and waiting until ready."""
    return gui.launch_proteus(project_path=project, wait_ready=wait_ready)


@mcp.tool()
def proteus_close(save: bool = False) -> dict[str, Any]:
    """Close running Proteus 8 windows cleanly (optionally saving first with Ctrl+S)."""
    return gui.close_proteus(save=save)


@mcp.tool()
def proteus_windows() -> dict[str, Any]:
    """List all visible Proteus windows including simulation popups (Digital Oscilloscope, Virtual Terminal, dialogs)."""
    return {"windows": gui.list_proteus_windows()}


@mcp.tool()
def proteus_sim_control(action: str) -> dict[str, Any]:
    """Control live Proteus simulation: 'play' (F12), 'pause', 'stop' (Shift+F12), or 'step' (F10)."""
    return gui.sim_control(action)


@mcp.tool()
def proteus_screenshot(
    out_path: str = "",
    with_grid: bool = False,
    grid_step: int = 50,
    window_filter: str = "",
) -> dict[str, Any]:
    """Capture the live Proteus main window or a simulation popup (e.g. window_filter='Virtual Terminal' or 'Oscilloscope')."""
    return gui.screenshot_proteus(
        out_path=out_path,
        with_grid=with_grid,
        grid_step=grid_step,
        window_filter=window_filter,
    )


@mcp.tool()
def proteus_gui_click(
    x: int,
    y: int,
    button: str = "left",
    clicks: int = 1,
    window_filter: str = "",
) -> dict[str, Any]:
    """Click at (x, y) relative to a live Proteus window (useful for pressing interactive BUTTONs or adjusting POT-HGs during simulation)."""
    return gui.gui_click(x=x, y=y, button=button, clicks=clicks, window_filter=window_filter)


@mcp.tool()
def proteus_gui_keys(keys: str, window_filter: str = "") -> dict[str, Any]:
    """Send a key or shortcut (e.g. 'f8', 'f12', 'ctrl+s', 'escape') to Proteus."""
    return gui.gui_keys(keys=keys, window_filter=window_filter)


@mcp.tool()
def proteus_gui_type(text: str, use_clipboard: bool = True, window_filter: str = "") -> dict[str, Any]:
    """Type or paste text into the currently focused Proteus dialog or Virtual Terminal."""
    return gui.gui_type(text=text, use_clipboard=use_clipboard, window_filter=window_filter)


if __name__ == "__main__":
    mcp.run()
