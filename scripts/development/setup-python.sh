#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
RUNTIME_DIR="${ROOT_DIR}/services/agent-runtime"

if ! command -v uv >/dev/null 2>&1; then
  echo "Error: 'uv' is required. Install from https://docs.astral.sh/uv/" >&2
  exit 1
fi

echo "Syncing Python 3.12+ environment in ${RUNTIME_DIR}..."
cd "${RUNTIME_DIR}"
uv sync --python 3.12 --extra dev
echo "Python environment ready."
