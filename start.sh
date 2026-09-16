#!/usr/bin/env sh
set -eu
cd "$(dirname "$0")"
[ -d .venv ] || { echo "請先執行 ./setup.sh"; exit 1; }
. .venv/bin/activate
[ -f .env ] || cp .env.example .env
python app.py
