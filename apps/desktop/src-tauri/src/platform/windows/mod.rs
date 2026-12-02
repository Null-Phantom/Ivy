use std::ffi::c_void;
use std::os::windows::process::CommandExt;
use std::process::{Child, Command};

use windows::core::{BOOL, HSTRING, PWSTR};
use windows::Win32::Foundation::{CloseHandle, HWND, LPARAM, RECT, WPARAM};
use windows::Win32::Graphics::Gdi::{
    BitBlt, CreateCompatibleBitmap, CreateCompatibleDC, DeleteDC, DeleteObject, GetDC, GetDIBits,
    ReleaseDC, SelectObject, BITMAPINFO, BITMAPINFOHEADER, BI_RGB, DIB_RGB_COLORS, SRCCOPY,
};
use windows::Win32::System::Com::{
    CoCreateInstance, CoInitializeEx, CoUninitialize, CLSCTX_ALL, COINIT_MULTITHREADED,
};
use windows::Win32::System::Threading::{
    OpenProcess, QueryFullProcessImageNameW, PROCESS_NAME_WIN32, PROCESS_QUERY_LIMITED_INFORMATION,
};
use windows::Win32::UI::Accessibility::{
    CUIAutomation, IUIAutomation, IUIAutomationElement, IUIAutomationInvokePattern,
    IUIAutomationTreeWalker, UIA_InvokePatternId,
};
use windows::Win32::UI::Input::KeyboardAndMouse::{
    SendInput, INPUT, INPUT_0, INPUT_KEYBOARD, INPUT_MOUSE, KEYBDINPUT, KEYBD_EVENT_FLAGS,
    KEYEVENTF_KEYUP, KEYEVENTF_UNICODE, MOUSEEVENTF_ABSOLUTE, MOUSEEVENTF_LEFTDOWN,
    MOUSEEVENTF_LEFTUP, MOUSEEVENTF_MOVE, MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP,
    MOUSEEVENTF_VIRTUALDESK, MOUSEEVENTF_WHEEL, MOUSEINPUT, VIRTUAL_KEY, VK_BACK, VK_CONTROL,
    VK_DOWN, VK_END, VK_ESCAPE, VK_HOME, VK_LEFT, VK_LMENU, VK_LSHIFT, VK_LWIN, VK_NEXT, VK_PRIOR,
    VK_RETURN, VK_RIGHT, VK_SPACE, VK_TAB, VK_UP,
};
use windows::Win32::UI::WindowsAndMessaging::{
    EnumWindows, GetForegroundWindow, GetSystemMetrics, GetWindowRect, GetWindowTextW,
    GetWindowThreadProcessId, IsWindowVisible, PostMessageW, SetForegroundWindow,
    SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN, SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN, WM_CLOSE,
};

use crate::permissions::{DesktopPlatform, PermissionEntry, PermissionGrantState, PermissionScope};
use crate::platform::{
    encode_rgba_to_png_base64, utc_now_rfc3339, DesktopAutomationCapability, ElementQueryDto,
    LaunchOutcome, MouseActionDto, PlatformBackend, PlatformError, ScreenBoundsDto,
    ScreenCaptureDto, UiElementDto, WindowInfoDto,
};

const CREATE_NO_WINDOW: u32 = 0x0800_0000;

const WINDOWS_ALLOWED_APPS: [(&str, &str, &str); 5] = [
    ("calculator", "calc.exe", "Calculator"),
    ("notepad", "notepad.exe", "Notepad"),
    ("mspaint", "mspaint.exe", "Paint"),
    ("explorer", "explorer.exe", "Explorer"),
    ("chrome", "chrome.exe", "Google Chrome"),
];

pub struct WindowsPlatform;

struct ComGuard;
impl Drop for ComGuard {
    fn drop(&mut self) {
        unsafe { CoUninitialize() };
    }
}

fn init_uia() -> Result<(Option<ComGuard>, IUIAutomation), PlatformError> {
    unsafe {
        let hr = CoInitializeEx(None, COINIT_MULTITHREADED);
        let guard = hr.is_ok().then_some(ComGuard);
        let uia: IUIAutomation = CoCreateInstance(&CUIAutomation, None, CLSCTX_ALL)
            .map_err(|e| PlatformError::AutomationUnavailable(e.to_string()))?;
        Ok((guard, uia))
    }
}

fn process_image_name(pid: u32) -> String {
    if pid == 0 {
        return String::new();
    }
    unsafe {
        let Ok(handle) = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, false, pid) else {
            return String::new();
        };
        let mut buf = [0u16; 260];
        let mut len = buf.len() as u32;
        let ok = QueryFullProcessImageNameW(
            handle,
            PROCESS_NAME_WIN32,
            PWSTR(buf.as_mut_ptr()),
            &mut len,
        )
        .is_ok();
        let _ = CloseHandle(handle);
        if ok && len > 0 {
            let full = String::from_utf16_lossy(&buf[..len as usize]);
            std::path::Path::new(&full)
                .file_name()
                .and_then(|s| s.to_str())
                .unwrap_or(&full)
                .to_string()
        } else {
            String::new()
        }
    }
}

fn hwnd_to_window_info(hwnd: HWND, focused_hwnd: HWND) -> Option<WindowInfoDto> {
    unsafe {
        if !IsWindowVisible(hwnd).as_bool() {
            return None;
        }
        let mut title_buf = [0u16; 512];
        let len = GetWindowTextW(hwnd, &mut title_buf);
        if len <= 0 {
            return None;
        }
        let title = String::from_utf16_lossy(&title_buf[..len as usize]);
        let mut pid = 0u32;
        GetWindowThreadProcessId(hwnd, Some(&mut pid));
        let proc_name = process_image_name(pid);
        let app_name = proc_name.trim_end_matches(".exe").to_string();

        let mut rect = RECT::default();
        let bounds = if GetWindowRect(hwnd, &mut rect).is_ok() {
            Some(ScreenBoundsDto {
                x: f64::from(rect.left),
                y: f64::from(rect.top),
                width: f64::from((rect.right - rect.left).max(0)),
                height: f64::from((rect.bottom - rect.top).max(0)),
            })
        } else {
            None
        };

        Some(WindowInfoDto {
            window_id: format!("hwnd_{}", hwnd.0 as usize),
            app_name: if app_name.is_empty() {
                title.clone()
            } else {
                app_name
            },
            process_name: proc_name,
            pid,
            title,
            bounds,
            is_focused: hwnd == focused_hwnd,
        })
    }
}

struct EnumWindowsCollector {
    focused: HWND,
    items: Vec<(HWND, WindowInfoDto)>,
}

unsafe extern "system" fn enum_windows_proc(hwnd: HWND, lparam: LPARAM) -> BOOL {
    let collector = &mut *(lparam.0 as *mut EnumWindowsCollector);
    if let Some(info) = hwnd_to_window_info(hwnd, collector.focused) {
        collector.items.push((hwnd, info));
    }
    BOOL(1)
}

fn collect_windows() -> Vec<(HWND, WindowInfoDto)> {
    let focused = unsafe { GetForegroundWindow() };
    let mut collector = EnumWindowsCollector {
        focused,
        items: Vec::new(),
    };
    unsafe {
        let _ = EnumWindows(
            Some(enum_windows_proc),
            LPARAM(&mut collector as *mut EnumWindowsCollector as isize),
        );
    }
    collector.items
}

fn walk_uia_tree(
    walker: &IUIAutomationTreeWalker,
    element: &IUIAutomationElement,
    depth: u32,
    query: &ElementQueryDto,
    out: &mut Vec<(UiElementDto, IUIAutomationElement)>,
) {
    let max_depth = query.max_depth.unwrap_or(5).min(8);
    let limit = query.limit.unwrap_or(50).min(100);
    if depth > max_depth || out.len() >= limit {
        return;
    }

    unsafe {
        let role_id = element.CurrentControlType().map(|c| c.0).unwrap_or(0);
        let role = format!("UIA_{role_id}");
        let name = element
            .CurrentName()
            .map(|b| b.to_string())
            .unwrap_or_default();
        let enabled = element
            .CurrentIsEnabled()
            .map(|b| b.as_bool())
            .unwrap_or(true);
        let focused = element
            .CurrentHasKeyboardFocus()
            .map(|b| b.as_bool())
            .unwrap_or(false);
        let bounds = element
            .CurrentBoundingRectangle()
            .ok()
            .map(|r| ScreenBoundsDto {
                x: f64::from(r.left),
                y: f64::from(r.top),
                width: f64::from((r.right - r.left).max(0)),
                height: f64::from((r.bottom - r.top).max(0)),
            });

        let role_ok = query
            .role
            .as_deref()
            .is_none_or(|r| role.eq_ignore_ascii_case(r.trim()));
        let name_ok = query
            .name_contains
            .as_deref()
            .is_none_or(|n| name.to_lowercase().contains(&n.trim().to_lowercase()));

        if role_ok && name_ok && (!name.is_empty() || depth <= 1) {
            let idx = out.len();
            out.push((
                UiElementDto {
                    element_id: format!("uia_{idx}"),
                    role: role.clone(),
                    name: name.clone(),
                    value: None,
                    enabled,
                    focused,
                    bounds,
                    depth,
                    locator_hint: Some(format!("role={role} name='{name}'")),
                },
                element.clone(),
            ));
        }

        if depth == max_depth || out.len() >= limit {
            return;
        }

        if let Ok(mut child) = walker.GetFirstChildElement(element) {
            let mut count = 0;
            while count < 48 && out.len() < limit {
                walk_uia_tree(walker, &child, depth + 1, query, out);
                match walker.GetNextSiblingElement(&child) {
                    Ok(next) => child = next,
                    Err(_) => break,
                }
                count += 1;
            }
        }
    }
}

fn resolve_windows_vk(key: &str) -> Result<VIRTUAL_KEY, PlatformError> {
    let lower = key.trim().to_lowercase();
    if lower.len() == 1 {
        let b = lower.as_bytes()[0];
        if b.is_ascii_alphanumeric() {
            return Ok(VIRTUAL_KEY(u16::from(b.to_ascii_uppercase())));
        }
    }
    match lower.as_str() {
        "enter" | "return" => Ok(VK_RETURN),
        "tab" => Ok(VK_TAB),
        "space" => Ok(VK_SPACE),
        "backspace" | "delete" => Ok(VK_BACK),
        "escape" | "esc" => Ok(VK_ESCAPE),
        "up" | "arrowup" => Ok(VK_UP),
        "down" | "arrowdown" => Ok(VK_DOWN),
        "left" | "arrowleft" => Ok(VK_LEFT),
        "right" | "arrowright" => Ok(VK_RIGHT),
        "home" => Ok(VK_HOME),
        "end" => Ok(VK_END),
        "pageup" => Ok(VK_PRIOR),
        "pagedown" => Ok(VK_NEXT),
        other => Err(PlatformError::ExecutionFailed(format!(
            "Unsupported Windows virtual key '{other}'"
        ))),
    }
}

fn normalize_virtual_coords(x: f64, y: f64) -> (i32, i32) {
    unsafe {
        let vx = f64::from(GetSystemMetrics(SM_XVIRTUALSCREEN));
        let vy = f64::from(GetSystemMetrics(SM_YVIRTUALSCREEN));
        let vw = f64::from(GetSystemMetrics(SM_CXVIRTUALSCREEN).max(1));
        let vh = f64::from(GetSystemMetrics(SM_CYVIRTUALSCREEN).max(1));
        let nx = (((x - vx) * 65535.0) / vw).clamp(0.0, 65535.0) as i32;
        let ny = (((y - vy) * 65535.0) / vh).clamp(0.0, 65535.0) as i32;
        (nx, ny)
    }
}

impl PlatformBackend for WindowsPlatform {
    fn platform(&self) -> DesktopPlatform {
        DesktopPlatform::Windows
    }

    fn inspect_permissions(&self, now: &str, emergency_active: bool) -> Vec<PermissionEntry> {
        let uia_ok = init_uia().is_ok();
        let emergency_note = "Emergency stop is active; all capabilities halted.";

        let specs: [(PermissionScope, PermissionGrantState, String); 10] = [
            (
                PermissionScope::Microphone,
                PermissionGrantState::Granted,
                "WASAPI microphone capture governed by Windows Privacy settings.".to_string(),
            ),
            (
                PermissionScope::WakeWord,
                PermissionGrantState::Granted,
                "Local wake-word detection activates only when enabled by user.".to_string(),
            ),
            (
                PermissionScope::ScreenObservation,
                PermissionGrantState::Granted,
                "GDI desktop capture active with zero default frame persistence.".to_string(),
            ),
            (
                PermissionScope::Accessibility,
                if uia_ok {
                    PermissionGrantState::Granted
                } else {
                    PermissionGrantState::Unavailable
                },
                if uia_ok {
                    "Microsoft UI Automation COM (`IUIAutomation`) initialized.".to_string()
                } else {
                    "Microsoft UI Automation COM unavailable on this session.".to_string()
                },
            ),
            (
                PermissionScope::BrowserAutomation,
                PermissionGrantState::Granted,
                "Controlled Playwright Chromium automation enabled with approval policies."
                    .to_string(),
            ),
            (
                PermissionScope::DesktopAutomation,
                if uia_ok {
                    PermissionGrantState::Granted
                } else {
                    PermissionGrantState::Unavailable
                },
                "Windows UI Automation and SendInput desktop controls active (non-elevated UIPI scope).".to_string(),
            ),
            (
                PermissionScope::FileRead,
                PermissionGrantState::Granted,
                "Scoped workspace directory read access enabled.".to_string(),
            ),
            (
                PermissionScope::FileWrite,
                PermissionGrantState::Granted,
                "Scoped workspace directory write access enabled when toggled on.".to_string(),
            ),
            (
                PermissionScope::ApplicationLaunch,
                PermissionGrantState::Granted,
                "Allowlisted Windows app launcher enabled.".to_string(),
            ),
            (
                PermissionScope::Notifications,
                PermissionGrantState::Prompt,
                "Windows toast notification integration pending packaged MSIX identity.".to_string(),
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

    fn configure_background_command(&self, cmd: &mut Command) {
        cmd.creation_flags(CREATE_NO_WINDOW);
    }

    fn terminate_child(&self, child: &mut Child) -> Result<(), String> {
        child.kill().map_err(|e| e.to_string())?;
        let _ = child.wait();
        Ok(())
    }

    fn launch_allowed_application(&self, app_id: &str) -> Result<LaunchOutcome, PlatformError> {
        let normalized = app_id.trim().to_lowercase();
        let (_, exe, label) = WINDOWS_ALLOWED_APPS
            .into_iter()
            .find(|(id, _, _)| *id == normalized)
            .ok_or_else(|| PlatformError::DisallowedApplication(app_id.to_string()))?;

        Command::new(exe)
            .spawn()
            .map_err(|e| PlatformError::LaunchFailed(e.to_string()))?;

        Ok(LaunchOutcome {
            app_id: normalized,
            launched: true,
            platform: DesktopPlatform::Windows,
            detail: format!("Launched {label} ({exe}) via allowlisted Windows launcher."),
        })
    }

    fn close_allowed_application(&self, app_id: &str) -> Result<LaunchOutcome, PlatformError> {
        let normalized = app_id.trim().to_lowercase();
        let (_, exe, label) = WINDOWS_ALLOWED_APPS
            .into_iter()
            .find(|(id, _, _)| *id == normalized)
            .ok_or_else(|| PlatformError::DisallowedApplication(app_id.to_string()))?;

        let mut closed = 0usize;
        for (hwnd, info) in collect_windows() {
            if info.process_name.eq_ignore_ascii_case(exe) {
                unsafe {
                    if PostMessageW(Some(hwnd), WM_CLOSE, WPARAM(0), LPARAM(0)).is_ok() {
                        closed += 1;
                    }
                }
            }
        }

        Ok(LaunchOutcome {
            app_id: normalized,
            launched: closed > 0,
            platform: DesktopPlatform::Windows,
            detail: format!("Sent WM_CLOSE to {closed} window(s) for {label}."),
        })
    }

    fn desktop_automation_capability(&self) -> DesktopAutomationCapability {
        let uia_ok = init_uia().is_ok();
        DesktopAutomationCapability {
            platform: DesktopPlatform::Windows,
            interface_ready: true,
            execution_enabled: uia_ok,
            accessibility_granted: uia_ok,
            screen_capture_granted: true,
            note: "Windows UI Automation (`IUIAutomation`), GDI capture, and `SendInput` ready (non-UIPI scope).".to_string(),
        }
    }

    fn list_windows(&self) -> Result<Vec<WindowInfoDto>, PlatformError> {
        Ok(collect_windows()
            .into_iter()
            .map(|(_, info)| info)
            .collect())
    }

    fn active_window(&self) -> Result<WindowInfoDto, PlatformError> {
        let focused = unsafe { GetForegroundWindow() };
        if let Some(info) = hwnd_to_window_info(focused, focused) {
            return Ok(info);
        }
        Err(PlatformError::ElementNotFound(
            "No visible foreground Windows window found.".to_string(),
        ))
    }

    fn focus_window(&self, app_name_or_id: &str) -> Result<WindowInfoDto, PlatformError> {
        let needle = app_name_or_id.trim().to_lowercase();
        let target = collect_windows().into_iter().find(|(_, info)| {
            info.app_name.to_lowercase().contains(&needle)
                || info.title.to_lowercase().contains(&needle)
        });
        let Some((hwnd, _)) = target else {
            return Err(PlatformError::ElementNotFound(format!(
                "Window matching '{app_name_or_id}' not found."
            )));
        };
        unsafe {
            let _ = SetForegroundWindow(hwnd);
        }
        self.active_window()
    }

    fn capture_screen(&self) -> Result<ScreenCaptureDto, PlatformError> {
        unsafe {
            let vx = GetSystemMetrics(SM_XVIRTUALSCREEN);
            let vy = GetSystemMetrics(SM_YVIRTUALSCREEN);
            let width = GetSystemMetrics(SM_CXVIRTUALSCREEN);
            let height = GetSystemMetrics(SM_CYVIRTUALSCREEN);
            if width <= 0 || height <= 0 {
                return Err(PlatformError::ExecutionFailed(
                    "Invalid Windows virtual screen dimensions.".to_string(),
                ));
            }

            let screen_dc = GetDC(None);
            let mem_dc = CreateCompatibleDC(Some(screen_dc));
            let bmp = CreateCompatibleBitmap(screen_dc, width, height);
            let old = SelectObject(mem_dc, bmp.into());
            let blit_ok = BitBlt(
                mem_dc,
                0,
                0,
                width,
                height,
                Some(screen_dc),
                vx,
                vy,
                SRCCOPY,
            )
            .is_ok();

            let mut bmi = BITMAPINFO::default();
            bmi.bmiHeader.biSize = std::mem::size_of::<BITMAPINFOHEADER>() as u32;
            bmi.bmiHeader.biWidth = width;
            bmi.bmiHeader.biHeight = -height;
            bmi.bmiHeader.biPlanes = 1;
            bmi.bmiHeader.biBitCount = 32;
            bmi.bmiHeader.biCompression = BI_RGB.0;

            let mut bgra = vec![0u8; (width as usize) * (height as usize) * 4];
            let scan_lines = if blit_ok {
                GetDIBits(
                    mem_dc,
                    bmp,
                    0,
                    height as u32,
                    Some(bgra.as_mut_ptr().cast::<c_void>()),
                    &mut bmi,
                    DIB_RGB_COLORS,
                )
            } else {
                0
            };

            let _ = SelectObject(mem_dc, old);
            let _ = DeleteObject(bmp.into());
            let _ = DeleteDC(mem_dc);
            let _ = ReleaseDC(None, screen_dc);

            if scan_lines == 0 {
                return Err(PlatformError::ExecutionFailed(
                    "GDI screen capture failed.".to_string(),
                ));
            }

            for chunk in bgra.chunks_exact_mut(4) {
                chunk.swap(0, 2);
            }
            let b64 = encode_rgba_to_png_base64(width as u32, height as u32, &bgra)?;
            Ok(ScreenCaptureDto {
                schema_version: "1.0.0".to_string(),
                width: width as u32,
                height: height as u32,
                mime_type: "image/png".to_string(),
                base64_png: b64,
                persisted: false,
                captured_at: utc_now_rfc3339(),
            })
        }
    }

    fn inspect_ui_elements(
        &self,
        query: &ElementQueryDto,
    ) -> Result<Vec<UiElementDto>, PlatformError> {
        let (_com, uia) = init_uia()?;
        unsafe {
            let root = if let Some(pid) = query.pid {
                let target_hwnd = collect_windows()
                    .into_iter()
                    .find(|(_, w)| w.pid == pid)
                    .map(|(h, _)| h)
                    .ok_or_else(|| {
                        PlatformError::ElementNotFound(format!("No visible window for PID {pid}"))
                    })?;
                uia.ElementFromHandle(target_hwnd)
                    .map_err(|e| PlatformError::ExecutionFailed(e.to_string()))?
            } else {
                let fg = GetForegroundWindow();
                uia.ElementFromHandle(fg)
                    .or_else(|_| uia.GetFocusedElement())
                    .map_err(|e| PlatformError::ExecutionFailed(e.to_string()))?
            };
            let walker = uia
                .ControlViewWalker()
                .map_err(|e| PlatformError::ExecutionFailed(e.to_string()))?;
            let mut results = Vec::new();
            walk_uia_tree(&walker, &root, 0, query, &mut results);
            Ok(results.into_iter().map(|(dto, _)| dto).collect())
        }
    }

    fn click_ui_element(&self, query: &ElementQueryDto) -> Result<UiElementDto, PlatformError> {
        let (_com, uia) = init_uia()?;
        unsafe {
            let fg = GetForegroundWindow();
            let root = uia
                .ElementFromHandle(fg)
                .or_else(|_| uia.GetFocusedElement())
                .map_err(|e| PlatformError::ExecutionFailed(e.to_string()))?;
            let walker = uia
                .ControlViewWalker()
                .map_err(|e| PlatformError::ExecutionFailed(e.to_string()))?;
            let mut results = Vec::new();
            walk_uia_tree(&walker, &root, 0, query, &mut results);
            let Some((dto, el)) = results.into_iter().next() else {
                return Err(PlatformError::ElementNotFound(
                    "No UI Automation element matched query.".to_string(),
                ));
            };
            if let Ok(invoke) =
                el.GetCurrentPatternAs::<IUIAutomationInvokePattern>(UIA_InvokePatternId)
            {
                if invoke.Invoke().is_ok() {
                    return Ok(dto);
                }
            }
            if let Some(b) = &dto.bounds {
                self.perform_mouse_action(&MouseActionDto {
                    action: "left_click".to_string(),
                    x: b.x + b.width / 2.0,
                    y: b.y + b.height / 2.0,
                    delta_y: None,
                })?;
                return Ok(dto);
            }
            Err(PlatformError::ExecutionFailed(
                "UIA element does not support InvokePattern and has no bounding rectangle."
                    .to_string(),
            ))
        }
    }

    fn type_text_into_focused(&self, text: &str) -> Result<(), PlatformError> {
        let mut inputs = Vec::new();
        for unit in HSTRING::from(text).as_wide() {
            inputs.push(INPUT {
                r#type: INPUT_KEYBOARD,
                Anonymous: INPUT_0 {
                    ki: KEYBDINPUT {
                        wVk: VIRTUAL_KEY(0),
                        wScan: *unit,
                        dwFlags: KEYEVENTF_UNICODE,
                        time: 0,
                        dwExtraInfo: 0,
                    },
                },
            });
            inputs.push(INPUT {
                r#type: INPUT_KEYBOARD,
                Anonymous: INPUT_0 {
                    ki: KEYBDINPUT {
                        wVk: VIRTUAL_KEY(0),
                        wScan: *unit,
                        dwFlags: KEYEVENTF_UNICODE | KEYEVENTF_KEYUP,
                        time: 0,
                        dwExtraInfo: 0,
                    },
                },
            });
        }
        if inputs.is_empty() {
            return Ok(());
        }
        let sent = unsafe { SendInput(&inputs, std::mem::size_of::<INPUT>() as i32) };
        if sent == 0 {
            return Err(PlatformError::ExecutionFailed(
                "SendInput keyboard Unicode injection rejected (possible UIPI elevation mismatch)."
                    .to_string(),
            ));
        }
        Ok(())
    }

    fn press_shortcut_key(&self, key: &str, modifiers: &[String]) -> Result<(), PlatformError> {
        let vk = resolve_windows_vk(key)?;
        let mut mod_vks = Vec::new();
        for m in modifiers {
            match m.trim().to_lowercase().as_str() {
                "ctrl" | "control" => mod_vks.push(VK_CONTROL),
                "alt" | "option" => mod_vks.push(VK_LMENU),
                "shift" => mod_vks.push(VK_LSHIFT),
                "cmd" | "command" | "meta" | "super" | "win" => mod_vks.push(VK_LWIN),
                other => {
                    return Err(PlatformError::ExecutionFailed(format!(
                        "Unsupported modifier '{other}'"
                    )));
                }
            }
        }
        let mut inputs = Vec::new();
        for &m in &mod_vks {
            inputs.push(INPUT {
                r#type: INPUT_KEYBOARD,
                Anonymous: INPUT_0 {
                    ki: KEYBDINPUT {
                        wVk: m,
                        wScan: 0,
                        dwFlags: KEYBD_EVENT_FLAGS(0),
                        time: 0,
                        dwExtraInfo: 0,
                    },
                },
            });
        }
        inputs.push(INPUT {
            r#type: INPUT_KEYBOARD,
            Anonymous: INPUT_0 {
                ki: KEYBDINPUT {
                    wVk: vk,
                    wScan: 0,
                    dwFlags: KEYBD_EVENT_FLAGS(0),
                    time: 0,
                    dwExtraInfo: 0,
                },
            },
        });
        inputs.push(INPUT {
            r#type: INPUT_KEYBOARD,
            Anonymous: INPUT_0 {
                ki: KEYBDINPUT {
                    wVk: vk,
                    wScan: 0,
                    dwFlags: KEYEVENTF_KEYUP,
                    time: 0,
                    dwExtraInfo: 0,
                },
            },
        });
        for &m in mod_vks.iter().rev() {
            inputs.push(INPUT {
                r#type: INPUT_KEYBOARD,
                Anonymous: INPUT_0 {
                    ki: KEYBDINPUT {
                        wVk: m,
                        wScan: 0,
                        dwFlags: KEYEVENTF_KEYUP,
                        time: 0,
                        dwExtraInfo: 0,
                    },
                },
            });
        }
        let sent = unsafe { SendInput(&inputs, std::mem::size_of::<INPUT>() as i32) };
        if sent == 0 {
            return Err(PlatformError::ExecutionFailed(
                "SendInput shortcut rejected.".to_string(),
            ));
        }
        Ok(())
    }

    fn perform_mouse_action(&self, action: &MouseActionDto) -> Result<(), PlatformError> {
        let (nx, ny) = normalize_virtual_coords(action.x, action.y);
        let mut inputs = Vec::new();
        let move_flag = MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK;

        match action.action.trim().to_lowercase().as_str() {
            "move" => inputs.push(INPUT {
                r#type: INPUT_MOUSE,
                Anonymous: INPUT_0 {
                    mi: MOUSEINPUT {
                        dx: nx,
                        dy: ny,
                        mouseData: 0,
                        dwFlags: move_flag,
                        time: 0,
                        dwExtraInfo: 0,
                    },
                },
            }),
            "left_click" | "click" | "double_click" => {
                let count = if action.action == "double_click" {
                    2
                } else {
                    1
                };
                inputs.push(INPUT {
                    r#type: INPUT_MOUSE,
                    Anonymous: INPUT_0 {
                        mi: MOUSEINPUT {
                            dx: nx,
                            dy: ny,
                            mouseData: 0,
                            dwFlags: move_flag,
                            time: 0,
                            dwExtraInfo: 0,
                        },
                    },
                });
                for _ in 0..count {
                    inputs.push(INPUT {
                        r#type: INPUT_MOUSE,
                        Anonymous: INPUT_0 {
                            mi: MOUSEINPUT {
                                dx: nx,
                                dy: ny,
                                mouseData: 0,
                                dwFlags: MOUSEEVENTF_LEFTDOWN
                                    | MOUSEEVENTF_ABSOLUTE
                                    | MOUSEEVENTF_VIRTUALDESK,
                                time: 0,
                                dwExtraInfo: 0,
                            },
                        },
                    });
                    inputs.push(INPUT {
                        r#type: INPUT_MOUSE,
                        Anonymous: INPUT_0 {
                            mi: MOUSEINPUT {
                                dx: nx,
                                dy: ny,
                                mouseData: 0,
                                dwFlags: MOUSEEVENTF_LEFTUP
                                    | MOUSEEVENTF_ABSOLUTE
                                    | MOUSEEVENTF_VIRTUALDESK,
                                time: 0,
                                dwExtraInfo: 0,
                            },
                        },
                    });
                }
            }
            "right_click" => {
                inputs.push(INPUT {
                    r#type: INPUT_MOUSE,
                    Anonymous: INPUT_0 {
                        mi: MOUSEINPUT {
                            dx: nx,
                            dy: ny,
                            mouseData: 0,
                            dwFlags: move_flag | MOUSEEVENTF_RIGHTDOWN,
                            time: 0,
                            dwExtraInfo: 0,
                        },
                    },
                });
                inputs.push(INPUT {
                    r#type: INPUT_MOUSE,
                    Anonymous: INPUT_0 {
                        mi: MOUSEINPUT {
                            dx: nx,
                            dy: ny,
                            mouseData: 0,
                            dwFlags: MOUSEEVENTF_RIGHTUP,
                            time: 0,
                            dwExtraInfo: 0,
                        },
                    },
                });
            }
            "scroll" => {
                let dy = action.delta_y.unwrap_or(-3) * 120;
                inputs.push(INPUT {
                    r#type: INPUT_MOUSE,
                    Anonymous: INPUT_0 {
                        mi: MOUSEINPUT {
                            dx: nx,
                            dy: ny,
                            mouseData: dy as u32,
                            dwFlags: MOUSEEVENTF_WHEEL,
                            time: 0,
                            dwExtraInfo: 0,
                        },
                    },
                });
            }
            other => {
                return Err(PlatformError::ExecutionFailed(format!(
                    "Unsupported mouse action '{other}'"
                )));
            }
        }
        let sent = unsafe { SendInput(&inputs, std::mem::size_of::<INPUT>() as i32) };
        if sent == 0 {
            return Err(PlatformError::ExecutionFailed(
                "SendInput mouse action rejected.".to_string(),
            ));
        }
        Ok(())
    }
}
