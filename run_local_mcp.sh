#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

if [[ ! -x "$SCRIPT_DIR/.venv/bin/python" ]]; then
  echo "Ambiente .venv não encontrado. Crie com:" >&2
  echo "  uv venv --python 3.13 .venv && uv pip install --python .venv/bin/python -e '.[dev]'" >&2
  exit 1
fi

exec "$SCRIPT_DIR/.venv/bin/python" -m google_ads_mcp "$@"
