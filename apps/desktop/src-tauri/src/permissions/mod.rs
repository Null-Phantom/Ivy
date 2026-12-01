use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::RwLock;

use chrono::{SecondsFormat, Utc};
use serde::Serialize;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum DesktopPlatform {
    Macos,
    Windows,
    Linux,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum PermissionScope {
    Microphone,
    WakeWord,
    ScreenObservation,
    Accessibility,
    BrowserAutomation,
    DesktopAutomation,
    FileRead,
    FileWrite,
    ApplicationLaunch,
    Notifications,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum PermissionGrantState {
    Granted,
    Denied,
    Prompt,
    Restricted,
    Unavailable,
}

#[derive(Debug, Clone, Serialize)]
pub struct PermissionEntry {
    pub scope: PermissionScope,
    pub os_state: PermissionGrantState,
    pub user_enabled: bool,
    pub active_now: bool,
    pub reason: Option<String>,
    pub updated_at: String,
}

#[derive(Debug, Clone, Serialize)]
pub struct PermissionSnapshot {
    pub schema_version: &'static str,
    pub platform: DesktopPlatform,
    pub entries: Vec<PermissionEntry>,
    pub emergency_stop_active: bool,
    pub captured_at: String,
}

pub struct PermissionRegistry {
    platform: DesktopPlatform,
    emergency_stop_active: AtomicBool,
    emergency_reason: RwLock<Option<String>>,
}

impl PermissionRegistry {
    pub fn new(platform: DesktopPlatform) -> Self {
        Self {
            platform,
            emergency_stop_active: AtomicBool::new(false),
            emergency_reason: RwLock::new(None),
        }
    }

    pub fn is_emergency_stop_active(&self) -> bool {
        self.emergency_stop_active.load(Ordering::SeqCst)
    }

    pub fn trigger_emergency_stop(&self, reason: impl Into<String>) -> PermissionSnapshot {
        self.emergency_stop_active.store(true, Ordering::SeqCst);
        if let Ok(mut guard) = self.emergency_reason.write() {
            *guard = Some(reason.into());
        }
        self.snapshot()
    }

    pub fn reset_emergency_stop(&self) -> PermissionSnapshot {
        self.emergency_stop_active.store(false, Ordering::SeqCst);
        if let Ok(mut guard) = self.emergency_reason.write() {
            *guard = None;
        }
        self.snapshot()
    }

    pub fn snapshot(&self) -> PermissionSnapshot {
        let now = Utc::now().to_rfc3339_opts(SecondsFormat::Secs, true);
        let emergency_active = self.is_emergency_stop_active();
        let entries = crate::platform::baseline_permission_entries(&now, emergency_active);
        PermissionSnapshot {
            schema_version: "1.0.0",
            platform: self.platform,
            entries,
            emergency_stop_active: emergency_active,
            captured_at: now,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn emergency_stop_toggles_cleanly() {
        let reg = PermissionRegistry::new(DesktopPlatform::Macos);
        assert!(!reg.is_emergency_stop_active());

        let snap_on = reg.trigger_emergency_stop("user hotkey");
        assert!(snap_on.emergency_stop_active);
        assert!(snap_on.entries.iter().all(|e| !e.active_now));

        let snap_off = reg.reset_emergency_stop();
        assert!(!snap_off.emergency_stop_active);
    }
}
