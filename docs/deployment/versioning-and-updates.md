# Ivy — Versioning & Secure Update Strategy

## 1. Semantic Versioning (`MAJOR.MINOR.PATCH[-PRERELEASE]`)

- Version source of truth is synchronized across:
  - [tauri.conf.json](file:///c:/Users/Yug%20Mittal/Desktop/IVY/apps/desktop/src-tauri/tauri.conf.json) (`version`)
  - [Cargo.toml](file:///c:/Users/Yug%20Mittal/Desktop/IVY/apps/desktop/src-tauri/Cargo.toml) (`package.version`)
  - [pyproject.toml](file:///c:/Users/Yug%20Mittal/Desktop/IVY/services/agent-runtime/pyproject.toml) (`project.version`)
  - [ivy/__init__.py](file:///c:/Users/Yug%20Mittal/Desktop/IVY/services/agent-runtime/ivy/__init__.py) (`__version__`)
- Git tags follow `vMAJOR.MINOR.PATCH` (e.g. `v0.1.0` for stable, `v0.2.0-rc.1` for staging).
- Downgrades are rejected automatically by `is_newer_version()` in [manager.py](file:///c:/Users/Yug%20Mittal/Desktop/IVY/services/agent-runtime/ivy/updates/manager.py).

---

## 2. Cryptographic Verification & Update Lifecycle

Implemented in [UpdateManager](file:///c:/Users/Yug%20Mittal/Desktop/IVY/services/agent-runtime/ivy/updates/manager.py) and exposed via `/v1/updates/*`:

1. **Check (`POST /v1/updates/check`)**:
   - Enforces `https://` feed URLs (loopback `http://127.0.0.1` permitted in local tests only).
   - Verifies the manifest's **Ed25519** signature (`signature_b64`) over canonical JSON using the pinned public key (`IVY_UPDATE_PUBLIC_KEY_B64`). Tampered or unsigned manifests are rejected immediately (`400 policy_blocked`).
2. **Download (`POST /v1/updates/download`)**:
   - Downloads the target platform installer into `<updates_cache_dir>/staging/`.
   - Verifies exact byte size and **SHA-256** digest. On mismatch or network interruption, partial/corrupt files are deleted and state recovers cleanly to `failed_recovered`.
3. **User Confirmation & Install (`POST /v1/updates/install`)**:
   - Default policy has `auto_install=false` and `require_user_confirmation=true`.
   - Attempting to install without `user_confirmed=true` fails with `409 approval_required` — Ivy never silently installs updates without user consent.
   - Re-verifies SHA-256 immediately before installer handoff.
