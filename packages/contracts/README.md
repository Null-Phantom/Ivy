# `@ivy/contracts` / `ivy-contracts`

Canonical, versioned contract layer shared across the React/TypeScript UI and the Python 3.12+ FastAPI runtime.

## Source of Truth

- `schemas/*.schema.json` — Domain object contracts (`Task`, `ToolCall`, `ToolResult`, `Permission`, `Approval`, `VoiceSession`, `IvyError`).
- `events/*.schema.json` — Versioned `AppEventEnvelope` and discriminated event payloads.

## Generated Outputs

- `generated/ts/index.ts` — Strict Zod v4 validators and inferred TypeScript types.
- `generated/python/ivy_contracts/models.py` — Strict Pydantic v2 models and enums.

Never edit generated files directly. Update the JSON Schemas and run:

```bash
pnpm contracts:generate
pnpm contracts:verify
```
