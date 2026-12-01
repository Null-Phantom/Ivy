use std::os::windows::process::CommandExt;
use std::process::{Child, Command};

use crate::permissions::{DesktopPlatform, PermissionEntry, PermissionGrantState, PermissionScope};
use crate::platform::{DesktopAutomationCapability, LaunchOutcome, PlatformBackend, PlatformError};

const CREATE_NO_WINDOW: u32 = 0x0800_0000;

const WINDOWS_ALLOWED_APPS: [(&str, &str); 2] =
    [("calculator", "calc.exe"), ("notepad", "notepad.exe")];

pub struct WindowsPlatform;

impl PlatformBackend for WindowsPlatform {
    fn platform(&self) -> DesktopPlatform {
        DesktopPlatform::Windows
    }

    fn inspect_permissions(&self, now: &str, emergency_active: bool) -> Vec<PermissionEntry> {
        let reason = if emergency_active {
            "Emergency stop is active; all capabilities halted."
        } else {
            "Windows capability interface active; fine-grained OS prompts connect in Phase 4."
        };

        [
            (PermissionScope::Microphone, PermissionGrantState::Prompt),
            (PermissionScope::WakeWord, PermissionGrantState::Prompt),
            (
                PermissionScope::ScreenObservation,
                PermissionGrantState::Prompt,
            ),
            (PermissionScope::Accessibility, PermissionGrantState::Prompt),
            (
                PermissionScope::BrowserAutomation,
                PermissionGrantState::Prompt,
            ),
            (
                PermissionScope::DesktopAutomation,
                PermissionGrantState::Prompt,
            ),
            (PermissionScope::FileRead, PermissionGrantState::Prompt),
            (PermissionScope::FileWrite, PermissionGrantState::Prompt),
            (
                PermissionScope::ApplicationLaunch,
                PermissionGrantState::Granted,
            ),
            (PermissionScope::Notifications, PermissionGrantState::Prompt),
        ]
        .into_iter()
        .map(|(scope, os_state)| PermissionEntry {
            scope,
            os_state,
            user_enabled: os_state == PermissionGrantState::Granted && !emergency_active,
            active_now: false,
            reason: Some(reason.to_string()),
            updated_at: now.to_string(),
        })
        .collect()
    }

    fn configure_background_command(&self, cmd: &mut Command) {
        // Prevent console window flash when spawning Python sidecar on Windows 10/11.
        cmd.creation_flags(CREATE_NO_WINDOW);
    }

    fn terminate_child(&self, child: &mut Child) -> Result<(), String> {
        child.kill().map_err(|e| e.to_string())?;
        let _ = child.wait();
        Ok(())
    }

    fn launch_allowed_application(&self, app_id: &str) -> Result<LaunchOutcome, PlatformError> {
        let normalized = app_id.trim().to_lowercase();
        let (_, exe) = WINDOWS_ALLOWED_APPS
            .into_iter()
            .find(|(id, _)| *id == normalized)
            .ok_or_else(|| PlatformError::DisallowedApplication(app_id.to_string()))?;

        Command::new(exe)
            .spawn()
            .map_err(|e| PlatformError::LaunchFailed(e.to_string()))?;

        Ok(LaunchOutcome {
            app_id: normalized,
            launched: true,
            platform: DesktopPlatform::Windows,
            detail: format!("Launched {exe} via allowlisted Windows launcher."),
        })
    }

    fn desktop_automation_capability(&self) -> DesktopAutomationCapability {
        DesktopAutomationCapability {
            platform: DesktopPlatform::Windows,
            interface_ready: true,
            execution_enabled: false,
            accessibility_granted: false,
            screen_capture_granted: false,
            note: "Windows UI Automation interface defined; element actions execute in Phase 4.",
        }
    }
}
