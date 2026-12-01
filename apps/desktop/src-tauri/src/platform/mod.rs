#[cfg(target_os = "macos")]
pub mod macos;
#[cfg(target_os = "windows")]
pub mod windows;

use std::process::{Child, Command};
use std::sync::Arc;

use chrono::{SecondsFormat, Utc};
use serde::Serialize;
use thiserror::Error;

use crate::permissions::{DesktopPlatform, PermissionEntry};

#[derive(Debug, Error)]
pub enum PlatformError {
    #[error("Application '{0}' is not in the permitted launcher allowlist")]
    DisallowedApplication(String),
    #[error("Failed to launch application: {0}")]
    LaunchFailed(String),
    #[error("Desktop automation interface not yet enabled: {0}")]
    AutomationUnavailable(String),
}

#[derive(Debug, Clone, Serialize)]
pub struct LaunchOutcome {
    pub app_id: String,
    pub launched: bool,
    pub platform: DesktopPlatform,
    pub detail: String,
}

#[derive(Debug, Clone, Serialize)]
pub struct DesktopAutomationCapability {
    pub platform: DesktopPlatform,
    pub interface_ready: bool,
    pub execution_enabled: bool,
    pub accessibility_granted: bool,
    pub screen_capture_granted: bool,
    pub note: &'static str,
}

/// OS-neutral platform abstraction for process management, permissions,
/// safe application launching, and desktop automation capabilities.
pub trait PlatformBackend: Send + Sync {
    fn platform(&self) -> DesktopPlatform;
    fn inspect_permissions(&self, now: &str, emergency_active: bool) -> Vec<PermissionEntry>;
    fn configure_background_command(&self, cmd: &mut Command);
    fn terminate_child(&self, child: &mut Child) -> Result<(), String>;
    fn launch_allowed_application(&self, app_id: &str) -> Result<LaunchOutcome, PlatformError>;
    fn desktop_automation_capability(&self) -> DesktopAutomationCapability;
}

pub fn create_platform_backend() -> Arc<dyn PlatformBackend> {
    #[cfg(target_os = "macos")]
    {
        Arc::new(macos::MacosPlatform)
    }
    #[cfg(target_os = "windows")]
    {
        Arc::new(windows::WindowsPlatform)
    }
    #[cfg(not(any(target_os = "macos", target_os = "windows")))]
    {
        Arc::new(FallbackPlatform)
    }
}

pub fn current_platform() -> DesktopPlatform {
    #[cfg(target_os = "macos")]
    {
        DesktopPlatform::Macos
    }
    #[cfg(target_os = "windows")]
    {
        DesktopPlatform::Windows
    }
    #[cfg(not(any(target_os = "macos", target_os = "windows")))]
    {
        DesktopPlatform::Linux
    }
}

pub fn baseline_permission_entries(now: &str, emergency_active: bool) -> Vec<PermissionEntry> {
    create_platform_backend().inspect_permissions(now, emergency_active)
}

#[cfg(not(any(target_os = "macos", target_os = "windows")))]
struct FallbackPlatform;

#[cfg(not(any(target_os = "macos", target_os = "windows")))]
impl PlatformBackend for FallbackPlatform {
    fn platform(&self) -> DesktopPlatform {
        DesktopPlatform::Linux
    }

    fn inspect_permissions(&self, now: &str, _emergency_active: bool) -> Vec<PermissionEntry> {
        use crate::permissions::{PermissionGrantState, PermissionScope};
        [
            PermissionScope::Microphone,
            PermissionScope::WakeWord,
            PermissionScope::ScreenObservation,
            PermissionScope::Accessibility,
            PermissionScope::BrowserAutomation,
            PermissionScope::DesktopAutomation,
            PermissionScope::FileRead,
            PermissionScope::FileWrite,
            PermissionScope::ApplicationLaunch,
            PermissionScope::Notifications,
        ]
        .into_iter()
        .map(|scope| PermissionEntry {
            scope,
            os_state: PermissionGrantState::Unavailable,
            user_enabled: false,
            active_now: false,
            reason: Some("Linux desktop host probes not implemented".to_string()),
            updated_at: now.to_string(),
        })
        .collect()
    }

    fn configure_background_command(&self, _cmd: &mut Command) {}

    fn terminate_child(&self, child: &mut Child) -> Result<(), String> {
        child.kill().map_err(|e| e.to_string())?;
        let _ = child.wait();
        Ok(())
    }

    fn launch_allowed_application(&self, app_id: &str) -> Result<LaunchOutcome, PlatformError> {
        Err(PlatformError::DisallowedApplication(app_id.to_string()))
    }

    fn desktop_automation_capability(&self) -> DesktopAutomationCapability {
        DesktopAutomationCapability {
            platform: DesktopPlatform::Linux,
            interface_ready: false,
            execution_enabled: false,
            accessibility_granted: false,
            screen_capture_granted: false,
            note: "Desktop automation targets Windows 10/11 and macOS only.",
        }
    }
}

pub fn utc_now_rfc3339() -> String {
    Utc::now().to_rfc3339_opts(SecondsFormat::Secs, true)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn platform_backend_inspects_all_permission_scopes_and_rejects_unknown_apps() {
        let backend = create_platform_backend();
        let now = utc_now_rfc3339();
        let entries = backend.inspect_permissions(&now, false);
        assert_eq!(entries.len(), 10);
        assert!(matches!(
            backend.launch_allowed_application("rm -rf /"),
            Err(PlatformError::DisallowedApplication(_))
        ));
    }
}
