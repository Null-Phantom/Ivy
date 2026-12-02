# Ivy — Privacy & Telemetry Documentation

## 1. Privacy-by-Default Invariants

1. **Local-First Execution**: Task history, checkpoints, approval audit logs, and user-controlled memory reside locally in SQLite on the user's machine.
2. **Zero Default Media Persistence**:
   - `IVY_STORE_AUDIO_DEBUG=false` and `IVY_STORE_SCREENSHOTS=false` are enforced by default in [config.py](file:///c:/Users/Yug%20Mittal/Desktop/IVY/services/agent-runtime/ivy/core/config.py).
   - Microphone PCM buffers and desktop screenshots remain transient in memory and are discarded after the turn or verification completes.
3. **Idle Wake-Word Isolation**: When wake-word listening is idle, frames are processed strictly locally (`idle_cloud_bytes_sent = 0`). No audio leaves the device until wake activation or push-to-talk.
4. **User-Controlled Memory**: Users can inspect, edit, delete, disable memory capture, and clear conversation history at any time via `/v1/memory/*`. Sensitive credentials, passwords, tokens, private keys, and payment card numbers are refused automatically.

---

## 2. Logging & Crash Telemetry Filtering

- **Structured Log Redaction** ([logging.py](file:///c:/Users/Yug%20Mittal/Desktop/IVY/services/agent-runtime/ivy/observability/logging.py)): Automatically scrubs `token`, `secret`, `password`, `api_key`, `authorization`, `cookie`, `credential`, `sentry_dsn`, `base64_png`, `pcm16`, `raw_audio`, `screenshot`, and `private_key` fields to `[REDACTED]`.
- **Crash Reporting** ([metrics.py](file:///c:/Users/Yug%20Mittal/Desktop/IVY/services/agent-runtime/ivy/observability/metrics.py)): Telemetry upload is **disabled by default** (`telemetry_enabled=false`). Even when opted in, crash records exclude microphone audio, screenshots, task prompts, and credentials.
- **Credential Isolation**: API keys are stored solely in macOS Keychain or Windows Credential Manager by Rust and never written into frontend JavaScript bundles or logs.
