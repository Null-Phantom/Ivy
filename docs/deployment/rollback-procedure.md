# Ivy — Release Rollback Procedure

## 1. Immediate Update Feed Rollback (Zero-User-Impact Stop)

If a regression, crash spike, or security issue is detected after publishing `vX.Y.Z`:
1. **Yank / Revert `latest.json`**:
   - Re-run [sign_manifest.py](file:///c:/Users/Yug%20Mittal/Desktop/IVY/scripts/release/sign_manifest.py) pointing `latest.json` back to the last known-good version `vX.Y.(Z-1)` (or mark the GitHub Release as pre-release/draft and remove `latest.json` from the faulty tag).
   - Because `UpdateManager` checks `is_newer_version(manifest.version, current_version)`, users already on `vX.Y.Z` will not auto-downgrade unexpectedly, while users on `vX.Y.(Z-1)` stop receiving the bad update.
2. **Publish Hotfix Patch (`vX.Y.(Z+1)`)**:
   - Bump version (`Z+1`) in `tauri.conf.json`, `Cargo.toml`, `pyproject.toml`, and `ivy/__init__.py`.
   - Ship signed hotfix installers and signed `latest.json` via [release.yml](file:///c:/Users/Yug%20Mittal/Desktop/IVY/.github/workflows/release.yml).

---

## 2. Manual User Downgrade & Database Compatibility

- **Database Schema Safety**: SQLite migrations ([migrations/](file:///c:/Users/Yug%20Mittal/Desktop/IVY/services/agent-runtime/migrations)) are strictly additive (`CREATE TABLE IF NOT EXISTS`, `ALTER TABLE ADD COLUMN`) within the `1.0.0` contract schema.
- **User Rollback Steps**:
  1. Quit Ivy cleanly.
  2. Back up `ivy.db` (`%APPDATA%\ai.ivy.desktop\ivy.db` on Windows or `~/Library/Application Support/ai.ivy.desktop/ivy.db` on macOS).
  3. Uninstall the faulty version and install the prior signed `vX.Y.(Z-1)` installer.
  4. Re-launch Ivy and verify `/v1/health` and task history load cleanly.
