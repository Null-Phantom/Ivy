# Ivy — Phase 7 Performance Report (P50 / P95)

**Measured At:** `2026-12-02T10:29:51Z` (see raw data in [performance-metrics.json](file:///c:/Users/Yug%20Mittal/Desktop/IVY/docs/qa/performance-metrics.json))  
**Test Harness:** `services/agent-runtime/tests/test_phase7_performance.py` on Windows 11 (`win32`), Python `3.12.10`.

---

## 1. Latency Measurements (P50 / P95)

| Operation | Sample Size | Measured P50 (ms) | Measured P95 (ms) | Target Gate (P95) | Status |
| --- | --- | --- | --- | --- | --- |
| Application Startup (FastAPI + SQLite init + `/v1/health`) | 5 | 239.535 | 247.406 | `< 1000 ms` | **PASS** |
| Local IPC Responsiveness (`GET /v1/health`) | 25 | 4.782 | 5.223 | `< 100 ms` | **PASS** |
| Fast-Path Task Completion (`filesystem.create_directory`) | 10 | 99.741 | 133.977 | `< 500 ms` | **PASS** |
| LangGraph Planned Task (`understand -> plan -> execute -> verify -> finalize`) | 8 | 401.705 | 652.762 | `< 2000 ms` | **PASS** |
| Checkpoint Recovery (`POST /v1/tasks/{id}/resume`) | 8 | 66.827 | 73.881 | `< 500 ms` | **PASS** |
| Wake-Word Frame Detection (`process_frame`) | 10 | 0.918 | 1.511 | `< 50 ms` | **PASS** |
| Voice First-Response Latency (local test provider) | 10 | 6.452 | 7.623 | `< 500 ms` | **PASS** |
| Browser Automation (Playwright `open_url` + `observe_page` on local HTTP) | 3 | 51.596 | 566.152 | `< 5000 ms` | **PASS** |

*Note: Voice first-response and wake-word latencies measure local runtime orchestration overhead using deterministic in-memory voice/wake adapters; live cloud network round-trip latencies (OpenAI/Deepgram/ElevenLabs) depend on user network conditions and provider SLA.*

---

## 2. Memory & Frontend Bundle Footprint

- **Python Runtime Traced Memory Delta (`tracemalloc`)**:
  - Current allocated during benchmark: **2.989 MiB**
  - Peak allocated during benchmark (including LangGraph + Playwright client session): **4.704 MiB** (Target `< 256 MiB` -> **PASS**)
- **Frontend Production Bundle (`vite build`)**:
  - `dist/assets/index-B7ycoiVS.css`: **27.65 kB** (`6.10 kB` gzip)
  - `dist/assets/index-Bq5jpaFa.js`: **717.96 kB** (`220.96 kB` gzip)
  - `dist/assets/DigitalHumanStage-Dutj1R-R.js`: **1,050.75 kB** (`284.98 kB` gzip)

---

## 3. Unmeasured Hardware Metrics (Requiring Native Desktop Smoke Run)

- **3D Avatar Live WebGL FPS & GPU Utilization**: Verified in JSDOM/Vitest (`Avatar.test.tsx`); live GPU frame pacing (60 FPS target) must be measured inside the compiled Tauri WebView on Windows and macOS hardware.
- **Rust Tauri Host Process RSS & Cold Launch Time**: Pending `cargo` toolchain build on target OS.
