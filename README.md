# proteus-mcp — Proteus 8.x Professional MCP Server

A Model Context Protocol (**MCP**) server over `stdio` for **Labcenter Proteus 8.x Professional** on Windows.  
Build complete, simulation-ready `.pdsprj` schematics **directly on disk from installed `.LIB` component libraries** — no fragile pixel clicking — compile Arduino `.ino` firmware to `.hex`, preview layouts offline in PNG, and launch/simulate live in Proteus.

---

## Features

- **Full Local `.LIB` Library Indexer** (`proteus_search_library`, `proteus_device_info`)
  - Indexes all installed Proteus `DEVICE LIBRARY` (`.LIB`) files (e.g. `DEVICE.LIB`, `ACTIVE.LIB`, `DISPLAY.LIB`, `SYSDVC.LIB`, `ArduinoTEP.LIB`, `ANALOG.LIB`, `TTL.LIB`, `CMOS.LIB`, etc.).
  - Inspect exact pin names, pin numbers, orientations, relative grid coordinates, default values, and configurable properties *before* placing a component.
  - Built-in friendly aliases (`OSCILLOSCOPE` → `$IOSCILLOSCOPE`, `VIRTUAL TERMINAL` → `$IVIRTUAL TERMINAL`, `RESISTOR` → `RES`, `POTENTIOMETER` → `POT-HG`, `LCD 16X2` → `LM016L`, `PUSH BUTTON` → `BUTTON`).
- **One-Shot Declarative Schematic Builder** (`proteus_build_schematic`, `proteus_create_project`)
  - Creates a valid Proteus 8.6 `.pdsprj` completely from scratch using the bundled clean template (`templates/blank_default.pdsprj`).
  - Auto-embeds any component from local `.LIB` files directly into `ROOT.DSN`.
  - Orthogonal A\* maze router with component-body obstacle avoidance (never routes wires behind LCDs, Oscilloscopes, Virtual Terminals, or Arduino USB jacks!), explicit `via_x`/`via_y` bus corridors, junction taps, and `GND`/`POWER`/named terminals.
  - Sets component values and properties directly (including Arduino `PROGRAM=...hex`, `BAUDRATE`, `POS`, `CLOCK`).
- **Surgical Schematic Editing** (`proteus_place_component`, `proteus_move_component`, `proteus_delete_component`, `proteus_set_component`, `proteus_connect`, `proteus_tap`, `proteus_add_terminal`, `proteus_add_wire_label`, `proteus_delete_wire`, `proteus_add_generator`, `proteus_add_pwl`, `proteus_add_probe`, `proteus_set_rails`, `proteus_inspect_project`, `proteus_backup`).
- **Instant Offline PNG Preview** (`proteus_render_preview`)
  - Renders any `.pdsprj` schematic directly from `ROOT.DSN` to a grid-labeled PNG in <0.2s without opening Proteus.
- **Arduino `.ino` → `.hex` Compiler** (`proteus_compile_arduino`)
  - Auto-detects local `arduino-cli.exe` (bundled with Arduino IDE 2.x or in PATH) and local Arduino libraries to compile `.ino` sketches directly into Proteus-ready `.hex` files.
- **Live Proteus 8 Control & Simulation** (`proteus_launch`, `proteus_sim_control`, `proteus_windows`, `proteus_screenshot`, `proteus_gui_click`, `proteus_gui_keys`, `proteus_gui_type`, `proteus_close`).

---

## Installation sous Linux (Proteus 8 via Wine / PlayOnLinux)

Version adaptée pour un Proteus 8 installé dans un préfixe Wine (détecté automatiquement dans
`$WINEPREFIX`, `~/.PlayOnLinux/wineprefix/*` puis `~/.wine`).

```bash
./install.sh            # .venv + dépendances + vérification de la détection
./install.sh --claude   # idem, puis enregistrement du serveur dans Claude Code
sudo apt install xdotool   # requis pour piloter la fenêtre Proteus (session X11)
```

Différences avec Windows :
- **Construction, édition, aperçu PNG, recherche en bibliothèque** : identiques, sans Wine ni Proteus ouvert.
- **Proteus 8.4** : la version installée est lue dans `TEMPLATES/DEFAULT.DTF`. Pour une 8.4 (FILEVER 805), les projets partent de
  `templates/blank_8.4.pdsprj` et les composants sont écrits au format 8.4 (en-tête de broches de 5 octets au lieu de 9, ROOT.CDB v3) ;
  un fichier 8.6 est refusé par Proteus 8.4. Le lecteur ROOT.DSN accepte les deux formats.
  En 8.4, les propriétés d'un composant de 50 octets au plus vont dans son étiquette PROPERTIES, au-delà elles suivent
  leur longueur (règle vérifiée dans Proteus 8.4 ; sinon : « Device '...' used but not in library »).
- **Chemins** : un chemin Linux passé en propriété (`PROGRAM=/home/.../fw.hex`) est converti en chemin Wine (`Z:\home\...\fw.hex`).
- **Lancement** (`proteus_launch`) : via le raccourci PlayOnLinux qui lance `PDS.EXE` s'il existe (réglages Wine et HiDPI conservés),
  sinon `wine PDS.EXE` dans le préfixe de Proteus. `PROTEUS_LAUNCH=wine` force le second mode.
  Proteus ne gère qu'une instance : fermer celle qui est ouverte avant de lancer, ou ouvrir le projet par *Fichier > Ouvrir*.
- **Fenêtres, captures, clavier, simulation** : `xdotool` + `mss` au lieu de Win32 (`gui_linux.py` ; `gui.py` choisit le backend).
- **Arduino** : `arduino-cli` cherché dans le `PATH`, `~/.local/bin`, `~/bin` ; données dans `~/.arduino15`.

### Tests

```bash
.venv/bin/python -m unittest discover -s tests -v          # formats 8.4/8.6, sans ouvrir Proteus
PROTEUS_SAMPLES=~/mes-projets .venv/bin/python -m unittest discover -s tests   # + relecture octet à octet de vrais projets
.venv/bin/python tests/check_in_proteus.py projet.pdsprj --simulate 5           # dans le vrai Proteus (Proteus fermé avant)
```

`check_in_proteus.py` ouvre le projet dans Proteus, capture chaque message d'erreur, lance la simulation (F12) si demandé,
enregistre des captures dans `proteus-check/`, puis ferme l'instance qu'il a lancée. Lancé directement par Wine,
Proteus s'affiche en « Demonstration » ; le chargement et la simulation y fonctionnent.

---

## Quick Install on Any Windows Laptop

### Prerequisites
- Windows 10/11 with **Proteus 8.x Professional** installed
- **Python 3.10+**
- *(Optional, for Arduino firmware compilation)* **Arduino IDE 2.x** or `arduino-cli` with `arduino:avr` installed

### 1-Click Setup (PowerShell)
```powershell
git clone https://github.com/zagorneanuadrian/proteus-mcp.git
cd proteus-mcp
.\install.ps1 -RegisterAntigravity
```

Without `-RegisterAntigravity`, `install.ps1` creates `.venv`, installs dependencies, checks your Proteus installation, and prints the exact JSON block to paste into **Antigravity**, **Claude Desktop**, **Cursor**, or **Codex**:

```json
{
  "mcpServers": {
    "proteus": {
      "command": "C:\\path\\to\\proteus-mcp\\.venv\\Scripts\\python.exe",
      "args": ["C:\\path\\to\\proteus-mcp\\server.py"]
    }
  }
}
```

### Environment Variables (Optional Overrides)
Proteus and Arduino CLI are auto-detected via Windows Registry and common install locations. To override manually:
- `PROTEUS_HOME` — directory containing `BIN\PDS.EXE` and `LIBRARY\`
- `ARDUINO_CLI` — path to `arduino-cli.exe`
- `ARDUINO_DIRECTORIES_DATA` — path to `Arduino15` folder containing `packages\` and `libraries\`

---

## Included Tools (30)

| Category | Tools |
| --- | --- |
| **Discovery** | `proteus_info`, `proteus_search_library`, `proteus_device_info` |
| **Build & Inspect** | `proteus_create_project`, `proteus_build_schematic`, `proteus_inspect_project`, `proteus_render_preview` |
| **Edit Parts** | `proteus_place_component`, `proteus_move_component`, `proteus_delete_component`, `proteus_set_component` |
| **Edit Wiring** | `proteus_connect`, `proteus_tap`, `proteus_add_terminal`, `proteus_add_wire_label`, `proteus_delete_wire` |
| **Simulation Objects** | `proteus_add_generator`, `proteus_add_pwl`, `proteus_add_probe`, `proteus_set_rails`, `proteus_backup` |
| **Firmware** | `proteus_compile_arduino` |
| **Live Proteus App** | `proteus_launch`, `proteus_close`, `proteus_windows`, `proteus_sim_control`, `proteus_screenshot`, `proteus_gui_click`, `proteus_gui_keys`, `proteus_gui_type` |

---

## License & Attribution

Distributed under the **MIT License** (see [LICENSE](LICENSE)).  
Core `ROOT.DSN` / `ROOT.CDB` binary reader/writer and maze router in `proteus_lib/` are derived from MIT-licensed work by Xedygen (`Xedygen/proteus-mcp`) — see [NOTICE.md](NOTICE.md).
