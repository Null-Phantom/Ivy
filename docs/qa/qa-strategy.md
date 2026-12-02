# Ivy — Phase 7 QA Strategy & Quality Gates

## 1. Scope & Integration Architecture

This QA strategy covers the integrated Ivy desktop assistant across its boundaries:

- **Presentation Layer (`apps/desktop/src`, `@ivy/ui`)**: React 19, TypeScript, Tailwind CSS, Zustand stores, 3D avatar stage (`@react-three/fiber`), keyboard/ARIA accessibility, reduced motion.
- **Contracts Boundary (`packages/contracts`)**: Canonical Draft 2020-12 JSON Schemas generating synchronized Pydantic v2 (`ivy_contracts`) and Zod v4 (`@ivy/contracts`) models.
- **Host Supervisor & Native Bridges (`apps/desktop/src-tauri`)**: Rust/Tauri sidecar lifecycle, CSPRNG IPC token, Keychain secret store, Windows UIA / macOS AX adapters.
- **AI Agent, Voice & Automation Runtime (`services/agent-runtime`)**: FastAPI localhost-only HTTP/WebSocket API, LangGraph orchestration + fast paths, SQLite checkpoints, bounded recovery, user-controlled memory, Playwright Chromium automation, and multilingual voice/wake-word pipelines.

---

## 2. Measurable Quality Gates

| Quality Gate | Target | Verification Method | Current Status |
| --- | --- | --- | --- |
| Contract Schema Parity | 100% pass across JSON Schema, Zod, Pydantic | `packages/contracts/tests/contracts.test.ts`, `tests/test_contracts_parity.py` | **PASS** (2/2 TS, 2/2 Python) |
| Task Lifecycle & Verification Accuracy | 100% of completed tasks carry `verification_evidence` (`verified`) | `tests/test_phase6_agent_memory_recovery.py`, `tests/test_phase7_e2e_workflows.py` | **PASS** |
| Duplicate External Actions | 0 duplicate external sends across retries or restarts | Persistent `idempotency_ledger` + payload-bound `payload_hash` | **PASS** (0 duplicates observed) |
| False Wake Activations (Idle Isolation) | 0 idle cloud bytes sent; wake requires explicit wake detector trigger | `tests/test_voice_engine.py`, `tests/test_phase7_e2e_workflows.py` | **PASS** (0 idle bytes) |
| Voice Interruption | Immediate audio cancellation & state transition on `interrupt` | `tests/test_voice_engine.py`, `tests/test_phase7_e2e_workflows.py` | **PASS** |
| Recovery & `ACTION_UNCERTAIN` | Bounded retries (`<= 2`); unverified external timeouts pause (`ACTION_UNCERTAIN`) | `tests/test_phase6_agent_memory_recovery.py`, `tests/test_phase7_security_and_reliability.py` | **PASS** |
| Security Regressions | 0 high/critical npm or PyPI vulnerabilities; 0 shell/path/auth bypasses | `pnpm audit`, `pip-audit`, `tests/test_phase7_security_and_reliability.py` | **PASS** |
| Crash / Unhandled Exception Rate | 0 unhandled runtime crashes in integrated test suites | Full Python (`40/40`) and JS (`18/18`) test suites | **PASS** (within test harness; native Rust pending) |
| Latency Gates (P95) | IPC `< 100ms`, Fast-path `< 500ms`, LangGraph `< 2000ms`, Recovery `< 500ms`, Wake `< 50ms`, Voice first-response `< 500ms`, Browser `< 5000ms` | `tests/test_phase7_performance.py` | **PASS** |

---

## 3. Regression Test Suite Organization

- `services/agent-runtime/tests/test_contracts_parity.py` — JSON Schema <-> Pydantic parity.
- `services/agent-runtime/tests/test_policy_and_persistence.py` — Policy engine & SQLite migrations.
- `services/agent-runtime/tests/test_security_and_api.py` — Auth, secret redaction, loopback binding.
- `services/agent-runtime/tests/test_tasks_and_websocket.py` — Task lifecycle, approval, WebSocket streaming.
- `services/agent-runtime/tests/test_tools_and_automation.py` — Tool catalog, filesystem jail, Playwright.
- `services/agent-runtime/tests/test_voice_engine.py` — VAD, wake word, multilingual prompts, lip-sync.
- `services/agent-runtime/tests/test_phase6_agent_memory_recovery.py` — Fast paths, LangGraph, payload-bound approvals, checkpoints, `ACTION_UNCERTAIN`, memory controls, injection defense.
- `services/agent-runtime/tests/test_phase7_e2e_workflows.py` — All 20 required E2E workflows.
- `services/agent-runtime/tests/test_phase7_security_and_reliability.py` — Security & fault-injection reliability suite.
- `services/agent-runtime/tests/test_phase7_performance.py` — P50/P95 latency and `tracemalloc` memory benchmark gate.
- `services/agent-runtime/tests/test_phase8_release_updates_observability.py` — Build hardening, Ed25519 signed updates, privacy-filtered crash reporting, and manifest signer.
- `packages/contracts/tests/contracts.test.ts` — JSON Schema <-> Zod parity.
- `packages/ui/src/index.test.tsx` — Design system UI components.
- `apps/desktop/tests/*.test.tsx` — React UI states, Tauri IPC bridge, Avatar, and Accessibility/Usability.
