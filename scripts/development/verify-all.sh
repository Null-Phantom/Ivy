#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "${ROOT_DIR}"

echo "==> 1. Verifying shared contracts..."
pnpm contracts:verify

echo "==> 2. Running frontend lint, format check, typecheck, tests & build..."
pnpm lint
pnpm format:check
pnpm typecheck
pnpm --filter @ivy/ui test
pnpm --filter @ivy/desktop test
pnpm build

echo "==> 3. Running Python 3.12 Ruff, Mypy & Pytest..."
(
  cd "${ROOT_DIR}/services/agent-runtime"
  uv run --python 3.12 ruff check .
  uv run --python 3.12 ruff format --check .
  uv run --python 3.12 mypy ivy tests
  uv run --python 3.12 pytest
)

echo "==> 4. Running Rust fmt, Clippy & Cargo tests..."
(
  cd "${ROOT_DIR}/apps/desktop/src-tauri"
  cargo fmt --check
  cargo clippy --all-targets -- -D warnings
  cargo test
)

echo "All Phase 0 checks passed."
