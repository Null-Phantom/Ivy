# ADR 0004: Desktop Automation, Browser Control, and Verification Architecture

- Status: Accepted (Phase 5)
- Date: 2026-12-02

## Context

Ivy must observe desktop context, operate supported native applications, automate web workflows through Playwright, manage scoped workspace folders, and recover or verify outcomes without turning into an unrestricted remote shell.

## Decision

### 1. Platform-Neutral Tool Registry (`ivy.tools.ToolRegistry`)

All desktop, browser, and filesystem actions pass through a single typed registry before any OS or browser side effect occurs. Every registered tool specifies:

- Strict Pydantic `input_schema` and `output_schema`.
- Deterministic `default_timeout_ms` enforced by `asyncio.wait_for`.
- Explicit `required_permission` / `required_permissions` checked against the synced host `PermissionSnapshot`.
- `risk_level` (`read_only`, `local_reversible`, `external_sensitive`, `destructive`) and `requires_approval`.
- Explicit `verification_strategy` and structured `error_codes`.
- Deduplication cache keyed by `(tool_name, idempotency_key)` for `external_sensitive` and `destructive` tools so interrupted or repeated requests never trigger blind duplicate side effects.

No arbitrary shell, `bash`, `powershell`, `os.system`, or `subprocess` execution tools are registered, and `PolicyEngine` explicitly blocks shell-prefixed tool names.

### 2. Authenticated Host Automation Bridge (`127.0.0.1:0`)

The Rust/Tauri desktop host exposes a loopback-only HTTP/1.1 bridge authenticated by a per-session 256-bit random bearer token (`IVY_HOST_BRIDGE_URL`, `IVY_HOST_BRIDGE_TOKEN`).

Before forwarding any request to `PlatformBackend`:

1. Constant-time bearer token check rejects unauthorized callers with `401`.
2. Active emergency stop halts all endpoints with `423 emergency_stop`.
3. `PermissionRegistry` enforces both OS grant status (`Granted`) and user toggle (`user_enabled`). User toggles can never elevate an OS-denied or pending TCC scope.

### 3. Native OS Adapters

- **macOS (`MacosPlatform`)**:
  - Uses `ApplicationServices` (`AXIsProcessTrusted`, `AXUIElementCreateApplication`, `AXUIElementCopyAttributeValue`, `AXUIElementPerformAction(kAXPressAction)`), `CoreGraphics` (`CGPreflightScreenCaptureAccess`, `CGWindowListCopyWindowInfo`, `CGEvent`), and `AppKit` (`NSWorkspace::sharedWorkspace()`).
  - Screen observation falls back from `CGDisplay::main().image()` to `/usr/sbin/screencapture -x -t png` targeting an RAII-unlinked transient temp file strictly **after** `CGPreflightScreenCaptureAccess()` succeeds. Screenshots remain `persisted = false`.
  - Allowlisted app launching/closing is constrained to verified user-facing utilities (`calculator`, `notes`, `textedit`, `calendar`, `safari`, `finder`).
- **Windows (`WindowsPlatform`)**:
  - Uses `windows` crate Win32 APIs: `IUIAutomation` (`CUIAutomation`, `ControlViewWalker`, `IUIAutomationInvokePattern`), `EnumWindows`, `GetForegroundWindow`, `SetForegroundWindow`, GDI `BitBlt` PNG encoding, and `SendInput` Unicode/VK injection.
  - Allowlisted apps are `calculator`, `notepad`, `mspaint`, and `explorer`.

### 4. Playwright Browser Automation (`PlaywrightBrowserManager`)

- Uses isolated Playwright Chromium contexts prioritizing ARIA accessibility snapshots (`locator.aria_snapshot()`), `get_by_role`, `get_by_label`, `get_by_placeholder`, `get_by_text`, and `data-testid` before CSS selectors.
- URLs are restricted strictly to `http://` and `https://` schemes (`file://`, `javascript:`, `data:`, and OS custom URI schemes are blocked).
- Extracted web page titles, ARIA trees, and control labels are normalized with control-character stripping, prompt-injection pattern neutralization, and `content_source: "untrusted_web_page"` tagging.
- Form filling/submission (`browser.fill_form`) and file downloads (`browser.download`) are classified `external_sensitive` with `requires_approval = true`; approved downloads are sanitized and isolated under `<workspace_root>/downloads`.

## Known Platform & Application Limitations

1. **macOS TCC & ScreenCaptureKit**: Packaged `.app` builds without signed entitlements or explicit user consent in System Settings -> Privacy & Security (Accessibility & Screen Recording) will return `permission_denied`; Ivy provides a deep-link button to open the appropriate System Settings pane cleanly without attempting TCC bypasses.
2. **Windows UIPI (User Interface Privilege Isolation)**: Ivy intentionally runs unprivileged (standard integrity level). Elevated Administrator tools, UAC prompts, and higher-integrity windows cannot be inspected or scripted by `SendInput` / non-privileged `IUIAutomation`.
3. **Unsupported Third-Party UI Surfaces**: Custom GPU-rendered games, fullscreen DirectX/Metal overlays, DRM-protected media players, and Electron/CEF apps launched without accessibility support may expose empty accessibility trees; tools return `element_not_found` or `unverified` (`ToolResultStatus.UNCERTAIN`) rather than hallucinating success.
4. **Coordinate Fallbacks**: `desktop.mouse_action` emits `VerificationStatus.UNVERIFIED` (`uncertain`) until a follow-up UI/screen check confirms the intended change.
