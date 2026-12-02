use std::ffi::c_void;
use std::process::{Child, Command};
use std::ptr;
use std::thread;
use std::time::{Duration, Instant};

use base64::Engine as _;
use core_foundation::array::{CFArrayGetCount, CFArrayGetValueAtIndex};
use core_foundation::base::{Boolean, CFRelease, CFType, CFTypeRef, TCFType};
use core_foundation::boolean::CFBoolean;
use core_foundation::dictionary::{CFDictionary, CFDictionaryGetValue};
use core_foundation::number::CFNumber;
use core_foundation::string::{CFString, CFStringRef};
use core_graphics::display::{CGDisplay, CGPoint, CGSize};
use core_graphics::event::{
    CGEvent, CGEventFlags, CGEventTapLocation, CGEventType, CGKeyCode, CGMouseButton, KeyCode,
    ScrollEventUnit,
};
use core_graphics::event_source::{CGEventSource, CGEventSourceStateID};
use core_graphics::window::{
    copy_window_info, kCGNullWindowID, kCGWindowListExcludeDesktopElements,
    kCGWindowListOptionOnScreenOnly,
};
use objc2::rc::autoreleasepool;
use objc2_app_kit::{NSApplicationActivationOptions, NSWorkspace};

use crate::permissions::{DesktopPlatform, PermissionEntry, PermissionGrantState, PermissionScope};
use crate::platform::{
    encode_rgba_to_png_base64, utc_now_rfc3339, DesktopAutomationCapability, ElementQueryDto,
    LaunchOutcome, MouseActionDto, PlatformBackend, PlatformError, ScreenBoundsDto,
    ScreenCaptureDto, UiElementDto, WindowInfoDto,
};

type AXError = i32;
type AXValueType = u32;
type AXUIElementRef = *const c_void;
type AXValueRef = *const c_void;

const AX_ERROR_SUCCESS: AXError = 0;
const AX_VALUE_CGPOINT_TYPE: AXValueType = 1;
const AX_VALUE_CGSIZE_TYPE: AXValueType = 2;

#[link(name = "ApplicationServices", kind = "framework")]
extern "C" {
    fn AXIsProcessTrusted() -> bool;
    fn AXUIElementCreateSystemWide() -> AXUIElementRef;
    fn AXUIElementCreateApplication(pid: libc::pid_t) -> AXUIElementRef;
    fn AXUIElementCopyAttributeValue(
        element: AXUIElementRef,
        attribute: CFStringRef,
        value: *mut CFTypeRef,
    ) -> AXError;
    fn AXUIElementSetAttributeValue(
        element: AXUIElementRef,
        attribute: CFStringRef,
        value: CFTypeRef,
    ) -> AXError;
    fn AXUIElementPerformAction(element: AXUIElementRef, action: CFStringRef) -> AXError;
    fn AXValueGetValue(value: AXValueRef, the_type: AXValueType, value_ptr: *mut c_void)
        -> Boolean;
}

#[link(name = "CoreGraphics", kind = "framework")]
extern "C" {
    fn CGPreflightScreenCaptureAccess() -> bool;
}

const MACOS_ALLOWED_APPS: [(&str, &str); 7] = [
    ("calculator", "Calculator"),
    ("notes", "Notes"),
    ("textedit", "TextEdit"),
    ("calendar", "Calendar"),
    ("safari", "Safari"),
    ("finder", "Finder"),
    ("chrome", "Google Chrome"),
];

struct OwnedCfType(CFTypeRef);

impl Drop for OwnedCfType {
    fn drop(&mut self) {
        if !self.0.is_null() {
            // SAFETY: `self.0` came from CoreFoundation/AX Create or Copy functions.
            unsafe {
                CFRelease(self.0);
            }
        }
    }
}

pub struct MacosPlatform;

impl MacosPlatform {
    pub fn is_accessibility_trusted() -> bool {
        // SAFETY: Pure ApplicationServices query taking no pointers.
        unsafe { AXIsProcessTrusted() }
    }

    pub fn has_screen_capture_access() -> bool {
        // SAFETY: Pure CoreGraphics query taking no pointers.
        unsafe { CGPreflightScreenCaptureAccess() }
    }

    fn require_accessibility() -> Result<(), PlatformError> {
        if !Self::is_accessibility_trusted() {
            return Err(PlatformError::PermissionDenied(
                "macOS Accessibility permission is required. Enable Ivy in System Settings > Privacy & Security > Accessibility.".to_string(),
            ));
        }
        Ok(())
    }

    fn require_screen_capture() -> Result<(), PlatformError> {
        if !Self::has_screen_capture_access() {
            return Err(PlatformError::PermissionDenied(
                "macOS Screen Recording permission is required. Enable Ivy in System Settings > Privacy & Security > Screen & System Audio Recording.".to_string(),
            ));
        }
        Ok(())
    }
}

fn frontmost_app_identity() -> (i32, String, String) {
    autoreleasepool(|_| {
        let workspace = NSWorkspace::sharedWorkspace();
        if let Some(app) = workspace.frontmostApplication() {
            let pid = app.processIdentifier();
            let name = app
                .localizedName()
                .map(|s| s.to_string())
                .unwrap_or_default();
            let bundle = app
                .bundleIdentifier()
                .map(|s| s.to_string())
                .unwrap_or_else(|| name.clone());
            return (pid, name, bundle);
        }
        (0, String::new(), String::new())
    })
}

fn cf_dict_string(dict: &CFDictionary<CFString, CFType>, key: &str) -> Option<String> {
    let cf_key = CFString::new(key);
    let raw = unsafe { CFDictionaryGetValue(dict.as_concrete_TypeRef(), cf_key.as_CFTypeRef()) };
    if raw.is_null() {
        return None;
    }
    let val = unsafe { CFType::wrap_under_get_rule(raw) };
    val.downcast::<CFString>().map(|s| s.to_string())
}

fn cf_dict_i64(dict: &CFDictionary<CFString, CFType>, key: &str) -> Option<i64> {
    let cf_key = CFString::new(key);
    let raw = unsafe { CFDictionaryGetValue(dict.as_concrete_TypeRef(), cf_key.as_CFTypeRef()) };
    if raw.is_null() {
        return None;
    }
    let val = unsafe { CFType::wrap_under_get_rule(raw) };
    val.downcast::<CFNumber>().and_then(|n| n.to_i64())
}

fn cf_dict_f64(dict: &CFDictionary<CFString, CFType>, key: &str) -> Option<f64> {
    let cf_key = CFString::new(key);
    let raw = unsafe { CFDictionaryGetValue(dict.as_concrete_TypeRef(), cf_key.as_CFTypeRef()) };
    if raw.is_null() {
        return None;
    }
    let val = unsafe { CFType::wrap_under_get_rule(raw) };
    val.downcast::<CFNumber>().and_then(|n| n.to_f64())
}

fn cf_dict_bounds(dict: &CFDictionary<CFString, CFType>, key: &str) -> Option<ScreenBoundsDto> {
    let cf_key = CFString::new(key);
    let raw = unsafe { CFDictionaryGetValue(dict.as_concrete_TypeRef(), cf_key.as_CFTypeRef()) };
    if raw.is_null() {
        return None;
    }
    let val = unsafe { CFType::wrap_under_get_rule(raw) };
    let bounds_dict = val.downcast::<CFDictionary>()?;
    let typed: CFDictionary<CFString, CFType> =
        unsafe { CFDictionary::wrap_under_get_rule(bounds_dict.as_concrete_TypeRef()) };
    let x = cf_dict_f64(&typed, "X")?;
    let y = cf_dict_f64(&typed, "Y")?;
    let width = cf_dict_f64(&typed, "Width")?;
    let height = cf_dict_f64(&typed, "Height")?;
    Some(ScreenBoundsDto {
        x,
        y,
        width: width.max(0.0),
        height: height.max(0.0),
    })
}

fn ax_copy_attr(el: AXUIElementRef, attr: &str) -> Option<OwnedCfType> {
    let key = CFString::new(attr);
    let mut out: CFTypeRef = ptr::null();
    // SAFETY: Caller passes valid `AXUIElementRef`; returned ref is retained under Copy Rule.
    let err = unsafe { AXUIElementCopyAttributeValue(el, key.as_concrete_TypeRef(), &mut out) };
    if err == AX_ERROR_SUCCESS && !out.is_null() {
        Some(OwnedCfType(out))
    } else {
        None
    }
}

fn ax_attr_string(el: AXUIElementRef, attr: &str) -> Option<String> {
    let owned = ax_copy_attr(el, attr)?;
    let val = unsafe { CFType::wrap_under_get_rule(owned.0) };
    val.downcast::<CFString>().map(|s| s.to_string())
}

fn ax_attr_bool(el: AXUIElementRef, attr: &str, default_val: bool) -> bool {
    let Some(owned) = ax_copy_attr(el, attr) else {
        return default_val;
    };
    let val = unsafe { CFType::wrap_under_get_rule(owned.0) };
    val.downcast::<CFBoolean>()
        .map(bool::from)
        .unwrap_or(default_val)
}

fn ax_attr_bounds(el: AXUIElementRef) -> Option<ScreenBoundsDto> {
    let pos_owned = ax_copy_attr(el, "AXPosition")?;
    let size_owned = ax_copy_attr(el, "AXSize")?;
    let mut pt = CGPoint::new(0.0, 0.0);
    let mut sz = CGSize::new(0.0, 0.0);
    let ok_pt = unsafe {
        AXValueGetValue(
            pos_owned.0,
            AX_VALUE_CGPOINT_TYPE,
            (&mut pt as *mut CGPoint).cast(),
        )
    };
    let ok_sz = unsafe {
        AXValueGetValue(
            size_owned.0,
            AX_VALUE_CGSIZE_TYPE,
            (&mut sz as *mut CGSize).cast(),
        )
    };
    if ok_pt != 0 && ok_sz != 0 {
        Some(ScreenBoundsDto {
            x: pt.x,
            y: pt.y,
            width: sz.width.max(0.0),
            height: sz.height.max(0.0),
        })
    } else {
        None
    }
}

struct AxTraversalState {
    items: Vec<(UiElementDto, OwnedCfType)>,
    max_depth: u32,
    limit: usize,
}

fn collect_ax_elements(
    el: AXUIElementRef,
    depth: u32,
    query: &ElementQueryDto,
    state: &mut AxTraversalState,
) {
    if depth > state.max_depth || state.items.len() >= state.limit {
        return;
    }

    let role = ax_attr_string(el, "AXRole").unwrap_or_else(|| "AXUnknown".to_string());
    let name = ax_attr_string(el, "AXTitle")
        .or_else(|| ax_attr_string(el, "AXDescription"))
        .or_else(|| ax_attr_string(el, "AXLabel"))
        .unwrap_or_default();
    let value = ax_attr_string(el, "AXValue");
    let enabled = ax_attr_bool(el, "AXEnabled", true);
    let focused = ax_attr_bool(el, "AXFocused", false);
    let bounds = ax_attr_bounds(el);

    let role_matches = query
        .role
        .as_deref()
        .is_none_or(|r| role.eq_ignore_ascii_case(r.trim()));
    let name_matches = query.name_contains.as_deref().is_none_or(|needle| {
        let lower = needle.trim().to_lowercase();
        name.to_lowercase().contains(&lower)
            || value
                .as_deref()
                .is_some_and(|v| v.to_lowercase().contains(&lower))
    });

    if role_matches && name_matches && (!name.is_empty() || value.is_some() || depth <= 1) {
        let idx = state.items.len();
        // Retain another reference if we may perform AXPress later.
        let retained = unsafe { core_foundation::base::CFRetain(el) };
        state.items.push((
            UiElementDto {
                element_id: format!("ax_{idx}"),
                role: role.clone(),
                name: name.clone(),
                value,
                enabled,
                focused,
                bounds,
                depth,
                locator_hint: Some(format!("role={role} name='{name}'")),
            },
            OwnedCfType(retained),
        ));
    }

    if state.items.len() >= state.limit || depth == state.max_depth {
        return;
    }

    if let Some(children_owned) = ax_copy_attr(el, "AXChildren") {
        let arr_ref = children_owned.0 as core_foundation::array::CFArrayRef;
        let count = unsafe { CFArrayGetCount(arr_ref) };
        for i in 0..count.min(48) {
            if state.items.len() >= state.limit {
                break;
            }
            let child = unsafe { CFArrayGetValueAtIndex(arr_ref, i) };
            if !child.is_null() {
                collect_ax_elements(child, depth + 1, query, state);
            }
        }
    }
}

fn target_ax_root(pid_opt: Option<u32>) -> Result<OwnedCfType, PlatformError> {
    if let Some(pid) = pid_opt {
        let app_ref = unsafe { AXUIElementCreateApplication(pid as libc::pid_t) };
        if app_ref.is_null() {
            return Err(PlatformError::ExecutionFailed(format!(
                "Could not open AX element handle for PID {pid}"
            )));
        }
        return Ok(OwnedCfType(app_ref));
    }

    let sys = unsafe { AXUIElementCreateSystemWide() };
    if sys.is_null() {
        return Err(PlatformError::ExecutionFailed(
            "AXUIElementCreateSystemWide returned null".to_string(),
        ));
    }
    let sys_owned = OwnedCfType(sys);
    if let Some(focused_app) = ax_copy_attr(sys_owned.0, "AXFocusedApplication") {
        if let Some(focused_win) = ax_copy_attr(focused_app.0, "AXFocusedWindow") {
            return Ok(focused_win);
        }
        return Ok(focused_app);
    }
    let (front_pid, _, _) = frontmost_app_identity();
    if front_pid > 0 {
        let app_ref = unsafe { AXUIElementCreateApplication(front_pid) };
        if !app_ref.is_null() {
            return Ok(OwnedCfType(app_ref));
        }
    }
    Err(PlatformError::ElementNotFound(
        "No focused application or window available for accessibility query.".to_string(),
    ))
}

fn post_mouse_click(
    x: f64,
    y: f64,
    button: CGMouseButton,
    click_count: i64,
) -> Result<(), PlatformError> {
    let source = CGEventSource::new(CGEventSourceStateID::HIDSystemState).map_err(|()| {
        PlatformError::ExecutionFailed("CGEventSource creation failed".to_string())
    })?;
    let pt = CGPoint::new(x, y);
    let (down_type, up_type) = match button {
        CGMouseButton::Left | CGMouseButton::Center => {
            (CGEventType::LeftMouseDown, CGEventType::LeftMouseUp)
        }
        CGMouseButton::Right => (CGEventType::RightMouseDown, CGEventType::RightMouseUp),
    };

    for step in 1..=click_count {
        let down =
            CGEvent::new_mouse_event(source.clone(), down_type, pt, button).map_err(|()| {
                PlatformError::ExecutionFailed("Mouse down CGEvent failed".to_string())
            })?;
        let up = CGEvent::new_mouse_event(source.clone(), up_type, pt, button)
            .map_err(|()| PlatformError::ExecutionFailed("Mouse up CGEvent failed".to_string()))?;
        down.set_integer_value_field(
            core_graphics::event::EventField::MOUSE_EVENT_CLICK_STATE,
            step,
        );
        up.set_integer_value_field(
            core_graphics::event::EventField::MOUSE_EVENT_CLICK_STATE,
            step,
        );
        down.post(CGEventTapLocation::HID);
        up.post(CGEventTapLocation::HID);
        thread::sleep(Duration::from_millis(12));
    }
    Ok(())
}

fn resolve_macos_keycode(key: &str) -> Result<CGKeyCode, PlatformError> {
    match key.trim().to_lowercase().as_str() {
        "a" => Ok(KeyCode::ANSI_A),
        "b" => Ok(KeyCode::ANSI_B),
        "c" => Ok(KeyCode::ANSI_C),
        "d" => Ok(KeyCode::ANSI_D),
        "e" => Ok(KeyCode::ANSI_E),
        "f" => Ok(KeyCode::ANSI_F),
        "g" => Ok(KeyCode::ANSI_G),
        "h" => Ok(KeyCode::ANSI_H),
        "i" => Ok(KeyCode::ANSI_I),
        "j" => Ok(KeyCode::ANSI_J),
        "k" => Ok(KeyCode::ANSI_K),
        "l" => Ok(KeyCode::ANSI_L),
        "m" => Ok(KeyCode::ANSI_M),
        "n" => Ok(KeyCode::ANSI_N),
        "o" => Ok(KeyCode::ANSI_O),
        "p" => Ok(KeyCode::ANSI_P),
        "q" => Ok(KeyCode::ANSI_Q),
        "r" => Ok(KeyCode::ANSI_R),
        "s" => Ok(KeyCode::ANSI_S),
        "t" => Ok(KeyCode::ANSI_T),
        "u" => Ok(KeyCode::ANSI_U),
        "v" => Ok(KeyCode::ANSI_V),
        "w" => Ok(KeyCode::ANSI_W),
        "x" => Ok(KeyCode::ANSI_X),
        "y" => Ok(KeyCode::ANSI_Y),
        "z" => Ok(KeyCode::ANSI_Z),
        "0" => Ok(KeyCode::ANSI_0),
        "1" => Ok(KeyCode::ANSI_1),
        "2" => Ok(KeyCode::ANSI_2),
        "3" => Ok(KeyCode::ANSI_3),
        "4" => Ok(KeyCode::ANSI_4),
        "5" => Ok(KeyCode::ANSI_5),
        "6" => Ok(KeyCode::ANSI_6),
        "7" => Ok(KeyCode::ANSI_7),
        "8" => Ok(KeyCode::ANSI_8),
        "9" => Ok(KeyCode::ANSI_9),
        "enter" | "return" => Ok(KeyCode::RETURN),
        "tab" => Ok(KeyCode::TAB),
        "space" => Ok(KeyCode::SPACE),
        "backspace" | "delete" => Ok(KeyCode::DELETE),
        "escape" | "esc" => Ok(KeyCode::ESCAPE),
        "up" | "arrowup" => Ok(KeyCode::UP_ARROW),
        "down" | "arrowdown" => Ok(KeyCode::DOWN_ARROW),
        "left" | "arrowleft" => Ok(KeyCode::LEFT_ARROW),
        "right" | "arrowright" => Ok(KeyCode::RIGHT_ARROW),
        "home" => Ok(KeyCode::HOME),
        "end" => Ok(KeyCode::END),
        "pageup" => Ok(KeyCode::PAGE_UP),
        "pagedown" => Ok(KeyCode::PAGE_DOWN),
        other => Err(PlatformError::ExecutionFailed(format!(
            "Unsupported shortcut key '{other}'"
        ))),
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
                PermissionGrantState::Granted,
                "CoreAudio microphone capture gated by macOS Microphone TCC when active."
                    .to_string(),
            ),
            (
                PermissionScope::WakeWord,
                PermissionGrantState::Granted,
                "On-device wake-word processing enabled locally only when activated.".to_string(),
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
                    "Screen Recording not granted in System Settings > Privacy & Security."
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
                    "Accessibility not granted in System Settings > Privacy & Security.".to_string()
                },
            ),
            (
                PermissionScope::BrowserAutomation,
                PermissionGrantState::Granted,
                "Controlled Playwright Chromium automation available with explicit approval gates."
                    .to_string(),
            ),
            (
                PermissionScope::DesktopAutomation,
                if ax_granted {
                    PermissionGrantState::Granted
                } else {
                    PermissionGrantState::Prompt
                },
                if ax_granted {
                    "macOS Accessibility AXUIElement + CoreGraphics input ready.".to_string()
                } else {
                    "Requires macOS Accessibility permission before clicking or typing.".to_string()
                },
            ),
            (
                PermissionScope::FileRead,
                PermissionGrantState::Granted,
                "Scoped workspace directory listing and read operations enabled.".to_string(),
            ),
            (
                PermissionScope::FileWrite,
                PermissionGrantState::Granted,
                "Scoped workspace directory creation / writes enabled when toggled on.".to_string(),
            ),
            (
                PermissionScope::ApplicationLaunch,
                PermissionGrantState::Granted,
                "Allowlisted macOS app launcher enabled via `/usr/bin/open -a`.".to_string(),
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

    fn configure_background_command(&self, _cmd: &mut Command) {}

    fn terminate_child(&self, child: &mut Child) -> Result<(), String> {
        let pid = child.id() as libc::pid_t;
        // SAFETY: Direct SIGTERM to spawned child PID.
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
            detail: format!("Launched {app_name} via allowlisted macOS NSWorkspace/open launcher."),
        })
    }

    fn close_allowed_application(&self, app_id: &str) -> Result<LaunchOutcome, PlatformError> {
        let normalized = app_id.trim().to_lowercase();
        let (_, app_name) = MACOS_ALLOWED_APPS
            .into_iter()
            .find(|(id, _)| *id == normalized)
            .ok_or_else(|| PlatformError::DisallowedApplication(app_id.to_string()))?;

        let closed = autoreleasepool(|_| {
            let workspace = NSWorkspace::sharedWorkspace();
            let apps = workspace.runningApplications();
            let mut count = 0usize;
            for app in apps {
                let localized = app
                    .localizedName()
                    .map(|s| s.to_string())
                    .unwrap_or_default();
                if localized.eq_ignore_ascii_case(app_name) && app.terminate() {
                    count += 1;
                }
            }
            count
        });

        Ok(LaunchOutcome {
            app_id: normalized,
            launched: closed > 0,
            platform: DesktopPlatform::Macos,
            detail: if closed > 0 {
                format!("Sent graceful terminate() to {app_name} via NSRunningApplication.")
            } else {
                format!("{app_name} was not running or declined graceful termination.")
            },
        })
    }

    fn desktop_automation_capability(&self) -> DesktopAutomationCapability {
        let ax = Self::is_accessibility_trusted();
        let sc = Self::has_screen_capture_access();
        DesktopAutomationCapability {
            platform: DesktopPlatform::Macos,
            interface_ready: true,
            execution_enabled: ax,
            accessibility_granted: ax,
            screen_capture_granted: sc,
            note: if ax && sc {
                "macOS Accessibility, Screen Recording, NSWorkspace, and CoreGraphics active."
                    .to_string()
            } else {
                "macOS AXUIElement & Screen Capture gated by System Settings Privacy permissions."
                    .to_string()
            },
        }
    }

    fn list_windows(&self) -> Result<Vec<WindowInfoDto>, PlatformError> {
        let (front_pid, _, _) = frontmost_app_identity();
        let mut windows = Vec::new();
        let Some(arr) = copy_window_info(
            kCGWindowListOptionOnScreenOnly | kCGWindowListExcludeDesktopElements,
            kCGNullWindowID,
        ) else {
            return Ok(windows);
        };

        for idx in 0..arr.len() {
            let Some(item_ptr) = arr.get(idx) else {
                continue;
            };
            let cf_type = unsafe { CFType::wrap_under_get_rule(*item_ptr) };
            let Some(raw_dict) = cf_type.downcast::<CFDictionary>() else {
                continue;
            };
            let dict: CFDictionary<CFString, CFType> =
                unsafe { CFDictionary::wrap_under_get_rule(raw_dict.as_concrete_TypeRef()) };
            let layer = cf_dict_i64(&dict, "kCGWindowLayer").unwrap_or(-1);
            if layer != 0 {
                continue;
            }
            let pid = cf_dict_i64(&dict, "kCGWindowOwnerPID").unwrap_or(0).max(0) as u32;
            let owner = cf_dict_string(&dict, "kCGWindowOwnerName").unwrap_or_default();
            let title = cf_dict_string(&dict, "kCGWindowName").unwrap_or_default();
            let win_num = cf_dict_i64(&dict, "kCGWindowNumber").unwrap_or(idx as i64);
            let bounds = cf_dict_bounds(&dict, "kCGWindowBounds");

            if owner.is_empty() && title.is_empty() {
                continue;
            }
            windows.push(WindowInfoDto {
                window_id: format!("cg_{win_num}"),
                app_name: owner.clone(),
                process_name: owner,
                pid,
                title,
                bounds,
                is_focused: front_pid > 0 && pid == front_pid as u32,
            });
        }
        Ok(windows)
    }

    fn active_window(&self) -> Result<WindowInfoDto, PlatformError> {
        let (front_pid, app_name, bundle) = frontmost_app_identity();
        let windows = self.list_windows()?;
        if let Some(focused) = windows.into_iter().find(|w| w.is_focused) {
            return Ok(focused);
        }
        if front_pid > 0 {
            let mut ax_title = String::new();
            if Self::is_accessibility_trusted() {
                let app_ref = unsafe { AXUIElementCreateApplication(front_pid) };
                if !app_ref.is_null() {
                    let owned_app = OwnedCfType(app_ref);
                    if let Some(win_ref) = ax_copy_attr(owned_app.0, "AXFocusedWindow") {
                        ax_title = ax_attr_string(win_ref.0, "AXTitle").unwrap_or_default();
                    }
                }
            }
            return Ok(WindowInfoDto {
                window_id: format!("pid_{front_pid}"),
                app_name,
                process_name: bundle,
                pid: front_pid as u32,
                title: ax_title,
                bounds: None,
                is_focused: true,
            });
        }
        Err(PlatformError::ElementNotFound(
            "No frontmost macOS window found.".to_string(),
        ))
    }

    fn focus_window(&self, app_name_or_id: &str) -> Result<WindowInfoDto, PlatformError> {
        let needle = app_name_or_id.trim().to_lowercase();
        let activated = autoreleasepool(|_| {
            let workspace = NSWorkspace::sharedWorkspace();
            for app in workspace.runningApplications() {
                let name = app
                    .localizedName()
                    .map(|s| s.to_string())
                    .unwrap_or_default();
                let bundle = app
                    .bundleIdentifier()
                    .map(|s| s.to_string())
                    .unwrap_or_default();
                if name.to_lowercase().contains(&needle) || bundle.to_lowercase().contains(&needle)
                {
                    let _ = app.activateWithOptions(NSApplicationActivationOptions::empty());
                    return Some((app.processIdentifier(), name));
                }
            }
            None
        });

        let Some((pid, _)) = activated else {
            return Err(PlatformError::ElementNotFound(format!(
                "Running application matching '{app_name_or_id}' not found."
            )));
        };

        if Self::is_accessibility_trusted() && pid > 0 {
            let app_ref = unsafe { AXUIElementCreateApplication(pid) };
            if !app_ref.is_null() {
                let owned_app = OwnedCfType(app_ref);
                let _ = unsafe {
                    AXUIElementSetAttributeValue(
                        owned_app.0,
                        CFString::new("AXFrontmost").as_concrete_TypeRef(),
                        CFBoolean::true_value().as_CFTypeRef(),
                    )
                };
            }
        }
        thread::sleep(Duration::from_millis(90));
        self.active_window()
    }

    fn capture_screen(&self) -> Result<ScreenCaptureDto, PlatformError> {
        Self::require_screen_capture()?;

        if let Some(image) = CGDisplay::main().image() {
            let width = image.width() as u32;
            let height = image.height() as u32;
            let bytes_per_row = image.bytes_per_row();
            let raw_data = image.data();
            let src = raw_data.bytes();
            let mut rgba = Vec::with_capacity((width as usize) * (height as usize) * 4);
            for y in 0..height as usize {
                let row = &src[y * bytes_per_row..];
                for x in 0..width as usize {
                    let off = x * 4;
                    if off + 3 < row.len() {
                        // macOS CGImage is typically BGRA_premultiplied; convert to PNG RGBA.
                        rgba.push(row[off + 2]);
                        rgba.push(row[off + 1]);
                        rgba.push(row[off]);
                        rgba.push(row[off + 3]);
                    }
                }
            }
            let b64 = encode_rgba_to_png_base64(width, height, &rgba)?;
            return Ok(ScreenCaptureDto {
                schema_version: "1.0.0".to_string(),
                width,
                height,
                mime_type: "image/png".to_string(),
                base64_png: b64,
                persisted: false,
                captured_at: utc_now_rfc3339(),
            });
        }

        // Fallback on macOS 15+ if legacy CGDisplayCreateImage is unavailable: Apple-signed
        // screencapture helper into transient unpersisted temp path deleted immediately.
        let temp_path = std::env::temp_dir().join(format!("ivy_cap_{}.png", uuid::Uuid::new_v4()));
        struct RemoveOnDrop(std::path::PathBuf);
        impl Drop for RemoveOnDrop {
            fn drop(&mut self) {
                let _ = std::fs::remove_file(&self.0);
            }
        }
        let _guard = RemoveOnDrop(temp_path.clone());
        let status = Command::new("/usr/sbin/screencapture")
            .arg("-x")
            .arg("-t")
            .arg("png")
            .arg(&temp_path)
            .status()
            .map_err(|e| PlatformError::ExecutionFailed(e.to_string()))?;
        if !status.success() {
            return Err(PlatformError::ExecutionFailed(
                "Screen capture failed despite permission check.".to_string(),
            ));
        }
        let bytes =
            std::fs::read(&temp_path).map_err(|e| PlatformError::ExecutionFailed(e.to_string()))?;
        let decoder = png::Decoder::new(std::io::Cursor::new(&bytes));
        let info = decoder
            .read_info()
            .map_err(|e| PlatformError::ExecutionFailed(e.to_string()))?;
        let dims = info.info();
        Ok(ScreenCaptureDto {
            schema_version: "1.0.0".to_string(),
            width: dims.width.max(1),
            height: dims.height.max(1),
            mime_type: "image/png".to_string(),
            base64_png: base64::engine::general_purpose::STANDARD.encode(&bytes),
            persisted: false,
            captured_at: utc_now_rfc3339(),
        })
    }

    fn inspect_ui_elements(
        &self,
        query: &ElementQueryDto,
    ) -> Result<Vec<UiElementDto>, PlatformError> {
        Self::require_accessibility()?;
        let root = target_ax_root(query.pid)?;
        let mut state = AxTraversalState {
            items: Vec::new(),
            max_depth: query.max_depth.unwrap_or(5).min(8),
            limit: query.limit.unwrap_or(50).min(100),
        };
        collect_ax_elements(root.0, 0, query, &mut state);
        Ok(state.items.into_iter().map(|(dto, _)| dto).collect())
    }

    fn click_ui_element(&self, query: &ElementQueryDto) -> Result<UiElementDto, PlatformError> {
        Self::require_accessibility()?;
        let root = target_ax_root(query.pid)?;
        let mut state = AxTraversalState {
            items: Vec::new(),
            max_depth: query.max_depth.unwrap_or(6).min(8),
            limit: query.limit.unwrap_or(30).min(80),
        };
        collect_ax_elements(root.0, 0, query, &mut state);

        let Some((dto, el_owned)) = state.items.into_iter().next() else {
            return Err(PlatformError::ElementNotFound(format!(
                "No AX element matched query (role={:?}, name={:?}).",
                query.role, query.name_contains
            )));
        };

        let press_err = unsafe {
            AXUIElementPerformAction(el_owned.0, CFString::new("AXPress").as_concrete_TypeRef())
        };
        if press_err == AX_ERROR_SUCCESS {
            return Ok(dto);
        }

        if let Some(bounds) = &dto.bounds {
            let cx = bounds.x + bounds.width / 2.0;
            let cy = bounds.y + bounds.height / 2.0;
            post_mouse_click(cx, cy, CGMouseButton::Left, 1)?;
            return Ok(dto);
        }

        Err(PlatformError::ExecutionFailed(format!(
            "Element '{}' rejected AXPress (AXError={press_err}) and has no screen bounds.",
            dto.name
        )))
    }

    fn type_text_into_focused(&self, text: &str) -> Result<(), PlatformError> {
        Self::require_accessibility()?;
        let source = CGEventSource::new(CGEventSourceStateID::HIDSystemState).map_err(|()| {
            PlatformError::ExecutionFailed("CGEventSource creation failed".to_string())
        })?;
        // Send small chunks (<= 16 UTF-16 code units) cleanly so macOS input queue never drops chars.
        let mut chunk = String::new();
        for ch in text.chars() {
            chunk.push(ch);
            if chunk.len() >= 12 {
                let down = CGEvent::new_keyboard_event(source.clone(), 0, true).map_err(|()| {
                    PlatformError::ExecutionFailed("Keyboard event failed".to_string())
                })?;
                down.set_string(&chunk);
                down.post(CGEventTapLocation::HID);
                let up = CGEvent::new_keyboard_event(source.clone(), 0, false).map_err(|()| {
                    PlatformError::ExecutionFailed("Keyboard event failed".to_string())
                })?;
                up.post(CGEventTapLocation::HID);
                chunk.clear();
                thread::sleep(Duration::from_millis(6));
            }
        }
        if !chunk.is_empty() {
            let down = CGEvent::new_keyboard_event(source.clone(), 0, true).map_err(|()| {
                PlatformError::ExecutionFailed("Keyboard event failed".to_string())
            })?;
            down.set_string(&chunk);
            down.post(CGEventTapLocation::HID);
            let up = CGEvent::new_keyboard_event(source, 0, false).map_err(|()| {
                PlatformError::ExecutionFailed("Keyboard event failed".to_string())
            })?;
            up.post(CGEventTapLocation::HID);
        }
        Ok(())
    }

    fn press_shortcut_key(&self, key: &str, modifiers: &[String]) -> Result<(), PlatformError> {
        Self::require_accessibility()?;
        let keycode = resolve_macos_keycode(key)?;
        let mut flags = CGEventFlags::CGEventFlagNull;
        for m in modifiers {
            match m.trim().to_lowercase().as_str() {
                "cmd" | "command" | "meta" | "super" => flags |= CGEventFlags::CGEventFlagCommand,
                "ctrl" | "control" => flags |= CGEventFlags::CGEventFlagControl,
                "alt" | "option" => flags |= CGEventFlags::CGEventFlagAlternate,
                "shift" => flags |= CGEventFlags::CGEventFlagShift,
                other => {
                    return Err(PlatformError::ExecutionFailed(format!(
                        "Unsupported modifier '{other}'"
                    )));
                }
            }
        }

        let source = CGEventSource::new(CGEventSourceStateID::HIDSystemState).map_err(|()| {
            PlatformError::ExecutionFailed("CGEventSource creation failed".to_string())
        })?;
        let down = CGEvent::new_keyboard_event(source.clone(), keycode, true)
            .map_err(|()| PlatformError::ExecutionFailed("Key down CGEvent failed".to_string()))?;
        down.set_flags(flags);
        down.post(CGEventTapLocation::HID);

        let up = CGEvent::new_keyboard_event(source, keycode, false)
            .map_err(|()| PlatformError::ExecutionFailed("Key up CGEvent failed".to_string()))?;
        up.set_flags(flags);
        up.post(CGEventTapLocation::HID);
        Ok(())
    }

    fn perform_mouse_action(&self, action: &MouseActionDto) -> Result<(), PlatformError> {
        Self::require_accessibility()?;
        let source = CGEventSource::new(CGEventSourceStateID::HIDSystemState).map_err(|()| {
            PlatformError::ExecutionFailed("CGEventSource creation failed".to_string())
        })?;
        let pt = CGPoint::new(action.x, action.y);

        match action.action.trim().to_lowercase().as_str() {
            "move" => {
                let ev = CGEvent::new_mouse_event(
                    source,
                    CGEventType::MouseMoved,
                    pt,
                    CGMouseButton::Left,
                )
                .map_err(|()| PlatformError::ExecutionFailed("Mouse move failed".to_string()))?;
                ev.post(CGEventTapLocation::HID);
                Ok(())
            }
            "left_click" | "click" => post_mouse_click(action.x, action.y, CGMouseButton::Left, 1),
            "double_click" => post_mouse_click(action.x, action.y, CGMouseButton::Left, 2),
            "right_click" => post_mouse_click(action.x, action.y, CGMouseButton::Right, 1),
            "scroll" => {
                let dy = action.delta_y.unwrap_or(-3);
                let ev = CGEvent::new_scroll_event(source, ScrollEventUnit::LINE, 1, dy, 0, 0)
                    .map_err(|()| {
                        PlatformError::ExecutionFailed("Scroll CGEvent failed".to_string())
                    })?;
                ev.post(CGEventTapLocation::HID);
                Ok(())
            }
            other => Err(PlatformError::ExecutionFailed(format!(
                "Unsupported mouse action '{other}'"
            ))),
        }
    }
}
