#!/usr/bin/env bash
cd "$(dirname "$0")" || exit 1
[[ -x .venv/bin/python ]] || { echo "Primero corra ./instalar.sh"; exit 1; }
exec .venv/bin/python -m narrador "$@"
