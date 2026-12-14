#!/usr/bin/env bash
# Installation Linux de proteus-mcp (Proteus 8 sous Wine / PlayOnLinux).
# Crée .venv, installe les dépendances, vérifie la détection de Proteus
# et, avec --claude, enregistre le serveur MCP dans Claude Code (portée utilisateur).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PY="$ROOT/.venv/bin/python"

echo "==> Environnement Python dans $ROOT/.venv"
[ -x "$PY" ] || python3 -m venv "$ROOT/.venv"
"$PY" -m pip install -q --upgrade pip
"$PY" -m pip install -q -r "$ROOT/requirements.txt"

echo "==> Détection de Proteus et d'arduino-cli"
"$PY" -c "import sys; sys.path.insert(0, r'$ROOT'); import env; \
print('Proteus      :', env.find_proteus_home()); \
print('Préfixe Wine :', env.find_wine_prefix()); \
print('Bibliothèques:', [str(d) for d in env.find_library_dirs()]); \
print('Arduino CLI  :', env.find_arduino_cli())"

command -v xdotool >/dev/null || echo "!! xdotool absent : le pilotage de la fenêtre Proteus (lancement, captures, simulation) est désactivé. Installer : sudo apt install xdotool"

if [ "${1:-}" = "--claude" ]; then
    claude mcp add proteus --scope user -- "$PY" "$ROOT/server.py"
    echo "==> Serveur 'proteus' enregistré dans Claude Code"
else
    echo
    echo "Configuration MCP (Claude Code : relancer avec --claude pour l'enregistrer) :"
    printf '{\n  "mcpServers": {\n    "proteus": {\n      "command": "%s",\n      "args": ["%s"]\n    }\n  }\n}\n' "$PY" "$ROOT/server.py"
fi
