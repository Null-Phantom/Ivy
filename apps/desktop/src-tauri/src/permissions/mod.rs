use std::collections::HashMap;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::RwLock;

use chrono::{SecondsFormat, Utc};
use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum DesktopPlatform {
    Macos,
    Windows,
    Linux,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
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

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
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
    user_overrides: RwLock<HashMap<PermissionScope, bool>>,
}

impl PermissionRegistry {
    pub fn new(platform: DesktopPlatform) -> Self {
        let mut defaults = HashMap::new();
        defaults.insert(PermissionScope::BrowserAutomation, true);
        defaults.insert(PermissionScope::FileRead, true);
        defaults.insert(PermissionScope::FileWrite, false);
        defaults.insert(PermissionScope::ApplicationLaunch, true);
        defaults.insert(PermissionScope::Notifications, true);

        Self {
            platform,
            emergency_stop_active: AtomicBool::new(false),
            emergency_reason: RwLock::new(None),
            user_overrides: RwLock::new(defaults),
        }
    }

    pub fn is_emergency_stop_active(&self) -> bool {
        self.emergency_stop_active.load(Ordering::SeqCst)
    }

    pub fn emergency_reason(&self) -> Option<String> {
        self.emergency_reason
            .read()
            .ok()
            .and_then(|guard| guard.clone())
    }

    pub fn set_user_enabled(&self, scope: PermissionScope, enabled: bool) -> PermissionSnapshot {
        if let Ok(mut guard) = self.user_overrides.write() {
            guard.insert(scope, enabled);
        }
        self.snapshot()
    }

    pub fn is_scope_permitted(&self, scope: PermissionScope) -> bool {
        if self.is_emergency_stop_active() {
            return false;
        }
        self.snapshot()
            .entries
            .into_iter()
            .find(|entry| entry.scope == scope)
            .map(|entry| {
                entry.os_state == PermissionGrantState::Granted
                    && entry.user_enabled
                    && entry.active_now
            })
            .unwrap_or(false)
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
        let mut entries = crate::platform::baseline_permission_entries(&now, emergency_active);
        let overrides = self
            .user_overrides
            .read()
            .map(|guard| guard.clone())
            .unwrap_or_default();

        for entry in &mut entries {
            let os_granted = entry.os_state == PermissionGrantState::Granted;
            if let Some(&override_enabled) = overrides.get(&entry.scope) {
                // OS-level TCC/permission state cannot be bypassed by a user toggle.
                entry.user_enabled = if os_granted { override_enabled } else { false };
            } else if !os_granted {
                entry.user_enabled = false;
            }
            entry.active_now = !emergency_active && os_granted && entry.user_enabled;
        }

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

    #[test]
    fn user_override_respects_os_grant_and_emergency_stop() {
        let reg = PermissionRegistry::new(DesktopPlatform::Macos);
        assert!(!reg.is_scope_permitted(PermissionScope::FileWrite));

        let enabled_snap = reg.set_user_enabled(PermissionScope::FileWrite, true);
        let file_write = enabled_snap
            .entries
            .iter()
            .find(|e| e.scope == PermissionScope::FileWrite)
            .expect("file_write entry");
        if file_write.os_state == PermissionGrantState::Granted {
            assert!(file_write.user_enabled);
            assert!(reg.is_scope_permitted(PermissionScope::FileWrite));

            reg.trigger_emergency_stop("safety test");
            assert!(!reg.is_scope_permitted(PermissionScope::FileWrite));
            reg.reset_emergency_stop();
        } else {
            assert!(!file_write.user_enabled);
            assert!(!reg.is_scope_permitted(PermissionScope::FileWrite));
        }

        // Any scope whose OS state is not Granted must remain disabled even if toggled on.
        let attempted = reg.set_user_enabled(PermissionScope::Accessibility, true);
        if let Some(ax) = attempted
            .entries
            .iter()
            .find(|e| e.scope == PermissionScope::Accessibility)
        {
            if ax.os_state != PermissionGrantState::Granted {
                assert!(!ax.user_enabled);
                assert!(!ax.active_now);
            }
        }
    }
}
