# ADR 0001: Shared Versioned Contracts (JSON Schema -> Pydantic v2 + Zod)

- **Status**: Accepted (Phase 0)
- **Date**: 2026-12-01

## Context

Ivy has a three-language architecture: React/TypeScript UI, Rust/Tauri desktop host, and Python 3.12+ FastAPI/LangGraph runtime. Manually maintaining parallel TypeScript types and Pydantic models leads to silent contract drift between the two-person team's modules.

## Decision

1. Canonical contract definitions live in `packages/contracts/schemas/` and `packages/contracts/events/` as JSON Schema (Draft 2020-12) files.
2. `packages/contracts/scripts/generate_contracts.py` deterministically generates:
   - `packages/contracts/generated/python/ivy_contracts/models.py` (Pydantic v2 `BaseModel` with `extra="forbid"`, `StrEnum`, discriminated `AppEventPayload`)
   - `packages/contracts/generated/ts/index.ts` (Zod v4 `z.strictObject`, discriminated unions, and inferred TypeScript types)
3. Shared valid and invalid test fixtures in `tests/fixtures/contracts/` are executed against AJV, Zod, and Pydantic v2 in CI (`pnpm contracts:verify` and `pytest`), and `--check` fails if generated code diverges from the canonical JSON Schemas.

## Consequences

- Cross-boundary PRs update JSON Schemas first and commit regenerated Python and TypeScript files in the same PR.
- Rust IPC payloads can consume the exact same canonical JSON Schemas in future milestones (e.g., via schema validation or Rust codegen) without changing the source of truth.
