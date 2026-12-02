pub mod bridge;
#[cfg(target_os = "macos")]
pub mod macos;
#[cfg(target_os = "windows")]
pub mod windows;

use std::process::{Child, Command};
use std::sync::Arc;

use base64::Engine as _;
use chrono::{SecondsFormat, Utc};
use serde::{Deserialize, Serialize};
use thiserror::Error;

use crate::permissions::{DesktopPlatform, PermissionEntry};

#[derive(Debug, Error)]
pub enum PlatformError {
    #[error("Application '{0}' is not in the permitted application allowlist")]
    DisallowedApplication(String),
    #[error("Failed to launch application: {0}")]
    LaunchFailed(String),
    #[error("OS permission denied: {0}")]
    PermissionDenied(String),
    #[error("Target UI element not found: {0}")]
    ElementNotFound(String),
    #[error("Desktop automation unavailable: {0}")]
    AutomationUnavailable(String),
    #[error("Desktop execution failed: {0}")]
    ExecutionFailed(String),
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ScreenBoundsDto {
    pub x: f64,
    pub y: f64,
    pub width: f64,
    pub height: f64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct WindowInfoDto {
    pub window_id: String,
    pub app_name: String,
    pub process_name: String,
    pub pid: u32,
    pub title: String,
    pub bounds: Option<ScreenBoundsDto>,
    pub is_focused: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UiElementDto {
    pub element_id: String,
    pub role: String,
    pub name: String,
    pub value: Option<String>,
    pub enabled: bool,
    pub focused: bool,
    pub bounds: Option<ScreenBoundsDto>,
    pub depth: u32,
    pub locator_hint: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ScreenCaptureDto {
    pub schema_version: String,
    pub width: u32,
    pub height: u32,
    pub mime_type: String,
    pub base64_png: String,
    pub persisted: bool,
    pub captured_at: String,
}

#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct ElementQueryDto {
    pub pid: Option<u32>,
    pub role: Option<String>,
    pub name_contains: Option<String>,
    pub max_depth: Option<u32>,
    pub limit: Option<usize>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct MouseActionDto {
    pub action: String, // "move" | "left_click" | "double_click" | "right_click" | "scroll"
    pub x: f64,
    pub y: f64,
    pub delta_y: Option<i32>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct LaunchOutcome {
    pub app_id: String,
    pub launched: bool,
    pub platform: DesktopPlatform,
    pub detail: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DesktopAutomationCapability {
    pub platform: DesktopPlatform,
    pub interface_ready: bool,
    pub execution_enabled: bool,
    pub accessibility_granted: bool,
    pub screen_capture_granted: bool,
    pub note: String,
}

/// Encode raw 8-bit RGBA pixels in memory to a base64 PNG string without writing to disk.
pub fn encode_rgba_to_png_base64(
    width: u32,
    height: u32,
    rgba: &[u8],
) -> Result<String, PlatformError> {
    let mut png_bytes = Vec::new();
    {
        let mut encoder = png::Encoder::new(&mut png_bytes, width, height);
        encoder.set_color(png::ColorType::Rgba);
        encoder.set_depth(png::BitDepth::Eight);
        let mut writer = encoder
            .write_header()
            .map_err(|e| PlatformError::ExecutionFailed(e.to_string()))?;
        writer
            .write_image_data(rgba)
            .map_err(|e| PlatformError::ExecutionFailed(e.to_string()))?;
    }
    Ok(base64::engine::general_purpose::STANDARD.encode(&png_bytes))
}

/// OS-neutral platform abstraction for process management, permissions,
/// safe application lifecycle, screen capture, UI tree inspection, and verified input.
pub trait PlatformBackend: Send + Sync {
    fn platform(&self) -> DesktopPlatform;
    fn inspect_permissions(&self, now: &str, emergency_active: bool) -> Vec<PermissionEntry>;
    fn configure_background_command(&self, cmd: &mut Command);
    fn terminate_child(&self, child: &mut Child) -> Result<(), String>;
    fn launch_allowed_application(&self, app_id: &str) -> Result<LaunchOutcome, PlatformError>;
    fn close_allowed_application(&self, app_id: &str) -> Result<LaunchOutcome, PlatformError>;
    fn desktop_automation_capability(&self) -> DesktopAutomationCapability;
    fn list_windows(&self) -> Result<Vec<WindowInfoDto>, PlatformError>;
    fn active_window(&self) -> Result<WindowInfoDto, PlatformError>;
    fn focus_window(&self, app_name_or_id: &str) -> Result<WindowInfoDto, PlatformError>;
    fn capture_screen(&self) -> Result<ScreenCaptureDto, PlatformError>;
    fn inspect_ui_elements(
        &self,
        query: &ElementQueryDto,
    ) -> Result<Vec<UiElementDto>, PlatformError>;
    fn click_ui_element(&self, query: &ElementQueryDto) -> Result<UiElementDto, PlatformError>;
    fn type_text_into_focused(&self, text: &str) -> Result<(), PlatformError>;
    fn press_shortcut_key(&self, key: &str, modifiers: &[String]) -> Result<(), PlatformError>;
    fn perform_mouse_action(&self, action: &MouseActionDto) -> Result<(), PlatformError>;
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

    fn close_allowed_application(&self, app_id: &str) -> Result<LaunchOutcome, PlatformError> {
        Err(PlatformError::DisallowedApplication(app_id.to_string()))
    }

    fn desktop_automation_capability(&self) -> DesktopAutomationCapability {
        DesktopAutomationCapability {
            platform: DesktopPlatform::Linux,
            interface_ready: false,
            execution_enabled: false,
            accessibility_granted: false,
            screen_capture_granted: false,
            note: "Desktop automation targets Windows 10/11 and macOS only.".to_string(),
        }
    }

    fn list_windows(&self) -> Result<Vec<WindowInfoDto>, PlatformError> {
        Err(PlatformError::AutomationUnavailable(
            "Windows and macOS supported only".to_string(),
        ))
    }

    fn active_window(&self) -> Result<WindowInfoDto, PlatformError> {
        Err(PlatformError::AutomationUnavailable(
            "Windows and macOS supported only".to_string(),
        ))
    }

    fn focus_window(&self, _app_name_or_id: &str) -> Result<WindowInfoDto, PlatformError> {
        Err(PlatformError::AutomationUnavailable(
            "Windows and macOS supported only".to_string(),
        ))
    }

    fn capture_screen(&self) -> Result<ScreenCaptureDto, PlatformError> {
        Err(PlatformError::AutomationUnavailable(
            "Windows and macOS supported only".to_string(),
        ))
    }

    fn inspect_ui_elements(
        &self,
        _query: &ElementQueryDto,
    ) -> Result<Vec<UiElementDto>, PlatformError> {
        Err(PlatformError::AutomationUnavailable(
            "Windows and macOS supported only".to_string(),
        ))
    }

    fn click_ui_element(&self, _query: &ElementQueryDto) -> Result<UiElementDto, PlatformError> {
        Err(PlatformError::AutomationUnavailable(
            "Windows and macOS supported only".to_string(),
        ))
    }

    fn type_text_into_focused(&self, _text: &str) -> Result<(), PlatformError> {
        Err(PlatformError::AutomationUnavailable(
            "Windows and macOS supported only".to_string(),
        ))
    }

    fn press_shortcut_key(&self, _key: &str, _modifiers: &[String]) -> Result<(), PlatformError> {
        Err(PlatformError::AutomationUnavailable(
            "Windows and macOS supported only".to_string(),
        ))
    }

    fn perform_mouse_action(&self, _action: &MouseActionDto) -> Result<(), PlatformError> {
        Err(PlatformError::AutomationUnavailable(
            "Windows and macOS supported only".to_string(),
        ))
    }
}

pub fn utc_now_rfc3339() -> String {
    Utc::now().to_rfc3339_opts(SecondsFormat::Secs, true)
}
