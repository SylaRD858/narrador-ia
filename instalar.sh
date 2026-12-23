#!/usr/bin/env bash
# Instalador para macOS y Linux.  ./instalar.sh            instala y configura
#                                 ./instalar.sh asistente  repite solo la configuración
set -euo pipefail
cd "$(dirname "$0")"
si() { read -r -p "$1 [S/n]: " r || r=""; [[ -z "$r" || "$r" =~ ^[sSyY] ]]; }

if [[ "${1:-}" != "asistente" ]]; then
  echo "== 1/4 Python"
  py=""
  for v in python3.12 python3.13 python3.11; do command -v "$v" >/dev/null && { py="$v"; break; }; done
  if [[ -z "$py" && "$(uname)" == "Darwin" ]]; then
    command -v brew >/dev/null || { echo "Instale Homebrew (brew.sh) o Python 3.12 (python.org) y repita."; exit 1; }
    brew install python@3.12; py="$(brew --prefix)/bin/python3.12"
  fi
  [[ -n "$py" ]] || { echo "Falta Python 3.11 o superior."; exit 1; }
  [[ -x .venv/bin/python ]] || "$py" -m venv .venv

  echo "== 2/4 Programa"
  .venv/bin/python -m pip install --quiet --upgrade pip
  .venv/bin/python -m pip install -r requirements-local.txt

  echo "== 3/4 Oído y lector de marcador (cerca de 1 GB)"
  if si "Permite órdenes por voz, oír al co-narrador y leer el marcador. ¿Instalarlo?"; then
    .venv/bin/python -m pip install -r requirements-ia.txt || echo "No se pudo; lo demás funciona igual."
  fi

  if [[ "$(uname)" == "Darwin" ]]; then
    echo "En Ajustes > Privacidad dé permiso de Micrófono y Grabación de pantalla a la Terminal."
  fi
fi
[[ -x .venv/bin/python ]] || { echo "Primero corra ./instalar.sh"; exit 1; }
echo "== 4/4 Asistente"
.venv/bin/python -m narrador asistente
echo; echo "Para arrancar: ./iniciar.sh"
