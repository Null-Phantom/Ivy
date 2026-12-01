use std::process::{Child, Command};
use std::thread;
use std::time::{Duration, Instant};

use crate::permissions::{DesktopPlatform, PermissionEntry, PermissionGrantState, PermissionScope};
use crate::platform::{DesktopAutomationCapability, LaunchOutcome, PlatformBackend, PlatformError};

#[link(name = "ApplicationServices", kind = "framework")]
extern "C" {
    fn AXIsProcessTrusted() -> bool;
}

#[link(name = "CoreGraphics", kind = "framework")]
extern "C" {
    fn CGPreflightScreenCaptureAccess() -> bool;
}

const MACOS_ALLOWED_APPS: [(&str, &str); 3] = [
    ("calculator", "Calculator"),
    ("notes", "Notes"),
    ("textedit", "TextEdit"),
];

pub struct MacosPlatform;

impl MacosPlatform {
    fn is_accessibility_trusted() -> bool {
        // SAFETY: `AXIsProcessTrusted` is a pure macOS ApplicationServices C function with no pointer arguments.
        unsafe { AXIsProcessTrusted() }
    }

    fn has_screen_capture_access() -> bool {
        // SAFETY: `CGPreflightScreenCaptureAccess` is a pure macOS CoreGraphics C function with no pointer arguments.
        unsafe { CGPreflightScreenCaptureAccess() }
    }
}

impl PlatformBackend for MacosPlatform {
    fn platform(&self) -> DesktopPlatform {
        DesktopPlatform::Macos
    }

    fn inspect_permissions(&self, now: &str, emergency_active: bool) -> Vec<PermissionEntry> {
        let ax_granted = Self::is_accessibility_trusted();
        let screen_granted = Self::has_screen_capture_access();

        let emergency_note = "Emergency stop is active; all capabilities halted.";

        let specs: [(PermissionScope, PermissionGrantState, String); 10] = [
            (
                PermissionScope::Microphone,
                PermissionGrantState::Prompt,
                "AVFoundation microphone probe connects with Phase 3/voice audio capture."
                    .to_string(),
            ),
            (
                PermissionScope::WakeWord,
                PermissionGrantState::Prompt,
                "Requires local microphone access and wake-word engine activation.".to_string(),
            ),
            (
                PermissionScope::ScreenObservation,
                if screen_granted {
                    PermissionGrantState::Granted
                } else {
                    PermissionGrantState::Prompt
                },
                if screen_granted {
                    "Verified via CGPreflightScreenCaptureAccess().".to_string()
                } else {
                    "Screen Recording not yet granted in System Settings > Privacy & Security."
                        .to_string()
                },
            ),
            (
                PermissionScope::Accessibility,
                if ax_granted {
                    PermissionGrantState::Granted
                } else {
                    PermissionGrantState::Prompt
                },
                if ax_granted {
                    "Verified via AXIsProcessTrusted().".to_string()
                } else {
                    "Accessibility not yet granted in System Settings > Privacy & Security."
                        .to_string()
                },
            ),
            (
                PermissionScope::BrowserAutomation,
                PermissionGrantState::Prompt,
                "Controlled Playwright browser automation initializes in Phase 4.".to_string(),
            ),
            (
                PermissionScope::DesktopAutomation,
                if ax_granted {
                    PermissionGrantState::Granted
                } else {
                    PermissionGrantState::Prompt
                },
                "Gated by macOS Accessibility trust; execution adapter connects in Phase 4."
                    .to_string(),
            ),
            (
                PermissionScope::FileRead,
                PermissionGrantState::Prompt,
                "Scoped per-task policy approval required.".to_string(),
            ),
            (
                PermissionScope::FileWrite,
                PermissionGrantState::Prompt,
                "Scoped per-task policy approval required.".to_string(),
            ),
            (
                PermissionScope::ApplicationLaunch,
                PermissionGrantState::Granted,
                "Allowlisted macOS app launch interface available via safe `open -a`.".to_string(),
            ),
            (
                PermissionScope::Notifications,
                PermissionGrantState::Prompt,
                "UNUserNotificationCenter status pending packaged bundle setup.".to_string(),
            ),
        ];

        specs
            .into_iter()
            .map(|(scope, os_state, reason)| PermissionEntry {
                scope,
                os_state,
                user_enabled: os_state == PermissionGrantState::Granted && !emergency_active,
                active_now: false,
                reason: Some(if emergency_active {
                    emergency_note.to_string()
                } else {
                    reason
                }),
                updated_at: now.to_string(),
            })
            .collect()
    }

    fn configure_background_command(&self, _cmd: &mut Command) {
        // Standard macOS child process without shell wrapper.
    }

    fn terminate_child(&self, child: &mut Child) -> Result<(), String> {
        let pid = child.id() as libc::pid_t;
        // SAFETY: Sending SIGTERM to the direct child PID spawned by RuntimeSupervisor.
        unsafe {
            libc::kill(pid, libc::SIGTERM);
        }

        let deadline = Instant::now() + Duration::from_secs(3);
        while Instant::now() < deadline {
            match child.try_wait() {
                Ok(Some(_)) => return Ok(()),
                Ok(None) => thread::sleep(Duration::from_millis(50)),
                Err(err) => return Err(err.to_string()),
            }
        }

        child.kill().map_err(|e| e.to_string())?;
        let _ = child.wait();
        Ok(())
    }

    fn launch_allowed_application(&self, app_id: &str) -> Result<LaunchOutcome, PlatformError> {
        let normalized = app_id.trim().to_lowercase();
        let (_, app_name) = MACOS_ALLOWED_APPS
            .into_iter()
            .find(|(id, _)| *id == normalized)
            .ok_or_else(|| PlatformError::DisallowedApplication(app_id.to_string()))?;

        let status = Command::new("/usr/bin/open")
            .arg("-a")
            .arg(app_name)
            .status()
            .map_err(|e| PlatformError::LaunchFailed(e.to_string()))?;

        if !status.success() {
            return Err(PlatformError::LaunchFailed(format!(
                "open -a {app_name} exited with status {status}"
            )));
        }

        Ok(LaunchOutcome {
            app_id: normalized,
            launched: true,
            platform: DesktopPlatform::Macos,
            detail: format!("Launched {app_name} via allowlisted macOS launcher."),
        })
    }

    fn desktop_automation_capability(&self) -> DesktopAutomationCapability {
        DesktopAutomationCapability {
            platform: DesktopPlatform::Macos,
            interface_ready: true,
            execution_enabled: false,
            accessibility_granted: Self::is_accessibility_trusted(),
            screen_capture_granted: Self::has_screen_capture_access(),
            note: "macOS Accessibility/Screen Recording probes active; UI element actions execute in Phase 4.",
        }
    }
}
