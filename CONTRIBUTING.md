# Contributing to Ivy

Thank you for contributing to Ivy. This repository supports a two-person core engineering team working concurrently across Rust, React/TypeScript, and Python while preserving strict safety, reliability, and contract guarantees.

---

## 1. Git & Branching Conventions

### Branch Naming

Use short, descriptive branch names prefixed by type:

- `feat/<scope>-<short-description>` (e.g., `feat/contracts-task-schema`)
- `fix/<scope>-<short-description>` (e.g., `fix/tauri-sidecar-shutdown`)
- `chore/<scope>-<short-description>` (e.g., `chore/ci-windows-cache`)
- `docs/<scope>-<short-description>` (e.g., `docs/adr-voice-provider`)
- `security/<scope>-<short-description>` (e.g., `security/ipc-token-rotation`)

### Recommended Branch Protection Rules (`main`)

Configure these GitHub repository settings on `main` as soon as the remote is hosted:

- Require pull requests before merging (at least 1 approving review from the other team member).
- Dismiss stale pull request approvals when new commits are pushed.
- Require status checks to pass before merging:
  - `contracts-and-schemas`
  - `frontend-lint-typecheck-test`
  - `python-lint-typecheck-test`
  - `rust-fmt-clippy-test` (macOS + Windows)
  - `security-scan`
- Require branches to be up to date before merging.
- Disallow force-pushes and branch deletion.
- Require linear history (squash merge or rebase merge).

---

## 2. Commit Conventions

Follow **Conventional Commits** (`<type>(<scope>): <imperative summary>`):

- `feat`: New capability or feature
- `fix`: Bug fix
- `refactor`: Code restructuring without behavioral change
- `docs`: Documentation only
- `test`: Adding or fixing tests
- `ci`: CI/CD workflow changes
- `build`: Packaging, installer, or dependency updates
- `chore`: Maintenance tasks
- `security`: Security hardening or vulnerability remediation

Examples:

- `feat(contracts): add versioned approval decision schema`
- `fix(runtime): enforce constant-time IPC bearer check`
- `docs(adr): record OpenAI Realtime vs decoupled TTS evaluation criteria`

---

## 3. Mandatory Engineering Workflow

Before implementing any feature:

1. Inspect existing modules and contracts (`packages/contracts/`).
2. Write or update an Architecture Decision Record in `docs/decisions/` for cross-boundary changes.
3. Update `packages/contracts/schemas/` first if the API/event boundary changes, then run `pnpm contracts:generate`.
4. Implement changes in small, reviewable commits without breaking working code or adding placeholder "mock" success paths.
5. Add unit/integration tests covering both happy paths and failure/cancellation cases.
6. Run full local verification before pushing:

```bash
./scripts/development/verify-all.sh
```

---

## 4. Code Quality & Formatting Standards

- **Frontend (TS/React)**: ESLint (flat config, strict TypeScript rules), Prettier, `tsc --noEmit`, Vitest.
- **Python**: `ruff check`, `ruff format --check`, `mypy` (strict mode), `pytest` with async support.
- **Rust**: `cargo fmt --check`, `cargo clippy --all-targets -- -D warnings`, `cargo test`.
- **Contracts**: Regenerated files must produce zero diff (`pnpm contracts:verify`), and all shared JSON fixtures must pass both Pydantic v2 and Zod validation.

---

## 5. Security Hygiene Checklist for Every PR

- [ ] No API keys, tokens, `.env` files, or private certificates committed.
- [ ] No `VITE_*` secret environment variables introduced in frontend code.
- [ ] No arbitrary shell execution exposed to an LLM or frontend command.
- [ ] Sensitive external actions require policy gating + user approval + idempotency key.
- [ ] Local HTTP/WS endpoints remain bound strictly to `127.0.0.1` and require IPC authentication.
- [ ] Exceptions are explicitly handled or logged with redaction, never silently swallowed.
