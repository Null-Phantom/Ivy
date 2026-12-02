use std::sync::Arc;
use std::time::Duration;

use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use tokio::io::{AsyncReadExt, AsyncWriteExt};
use tokio::net::{TcpListener, TcpStream};
use tokio::sync::oneshot;
use tokio::task::JoinHandle;
use tracing::{debug, warn};

use crate::permissions::{PermissionRegistry, PermissionScope};
use crate::platform::{ElementQueryDto, MouseActionDto, PlatformBackend, PlatformError};

const MAX_BODY_BYTES: usize = 1_048_576;
const IO_TIMEOUT: Duration = Duration::from_secs(5);

pub struct HostBridgeHandle {
    pub base_url: String,
    pub token: String,
    shutdown_tx: Option<oneshot::Sender<()>>,
    task: Option<JoinHandle<()>>,
}

impl HostBridgeHandle {
    pub async fn shutdown(&mut self) {
        if let Some(tx) = self.shutdown_tx.take() {
            let _ = tx.send(());
        }
        if let Some(task) = self.task.take() {
            let _ = task.await;
        }
    }
}

impl Drop for HostBridgeHandle {
    fn drop(&mut self) {
        if let Some(tx) = self.shutdown_tx.take() {
            let _ = tx.send(());
        }
    }
}

#[derive(Debug, Deserialize)]
struct FocusWindowRequest {
    app_name_or_id: String,
}

#[derive(Debug, Deserialize)]
struct AppRequest {
    app_id: String,
}

#[derive(Debug, Deserialize)]
struct TypeTextRequest {
    text: String,
}

#[derive(Debug, Deserialize)]
struct HotkeyRequest {
    key: String,
    #[serde(default)]
    modifiers: Vec<String>,
}

#[derive(Debug, Serialize)]
struct BridgeErrorEnvelope {
    error: BridgeErrorDetail,
}

#[derive(Debug, Serialize)]
struct BridgeErrorDetail {
    code: &'static str,
    message: String,
}

pub async fn start_host_bridge(
    platform: Arc<dyn PlatformBackend>,
    permissions: Arc<PermissionRegistry>,
) -> Result<HostBridgeHandle, String> {
    let token = generate_token()?;
    let listener = TcpListener::bind("127.0.0.1:0")
        .await
        .map_err(|e| format!("Failed to bind host automation bridge: {e}"))?;
    let addr = listener
        .local_addr()
        .map_err(|e| format!("Failed to inspect host bridge address: {e}"))?;
    let base_url = format!("http://{addr}");

    let expected_token = token.clone();
    let (shutdown_tx, mut shutdown_rx) = oneshot::channel::<()>();

    let task = tokio::spawn(async move {
        loop {
            tokio::select! {
                _ = &mut shutdown_rx => {
                    debug!("Host automation bridge shutting down cleanly.");
                    break;
                }
                accepted = listener.accept() => {
                    match accepted {
                        Ok((stream, _peer)) => {
                            let p = platform.clone();
                            let reg = permissions.clone();
                            let tok = expected_token.clone();
                            tokio::spawn(async move {
                                handle_connection(stream, p, reg, &tok).await;
                            });
                        }
                        Err(err) => {
                            warn!("Host bridge accept error: {err}");
                        }
                    }
                }
            }
        }
    });

    Ok(HostBridgeHandle {
        base_url,
        token,
        shutdown_tx: Some(shutdown_tx),
        task: Some(task),
    })
}

fn generate_token() -> Result<String, String> {
    let mut bytes = [0u8; 32];
    getrandom::fill(&mut bytes)
        .map_err(|e| format!("Failed to generate host bridge token: {e}"))?;
    Ok(bytes.iter().map(|b| format!("{b:02x}")).collect())
}

fn constant_time_eq(a: &[u8], b: &[u8]) -> bool {
    if a.len() != b.len() {
        return false;
    }
    let mut diff: u8 = 0;
    for (x, y) in a.iter().zip(b.iter()) {
        diff |= x ^ y;
    }
    diff == 0
}

struct ParsedHttpRequest {
    method: String,
    path: String,
    authorization: Option<String>,
    body: Vec<u8>,
}

async fn read_http_request(stream: &mut TcpStream) -> Result<ParsedHttpRequest, String> {
    let mut buf = Vec::with_capacity(4096);
    let mut chunk = [0u8; 4096];
    let header_end;

    loop {
        let n = tokio::time::timeout(IO_TIMEOUT, stream.read(&mut chunk))
            .await
            .map_err(|_| "Timed out reading HTTP headers".to_string())?
            .map_err(|e| format!("Socket read error: {e}"))?;
        if n == 0 {
            return Err("Client disconnected before sending headers".to_string());
        }
        buf.extend_from_slice(&chunk[..n]);
        if let Some(pos) = find_header_end(&buf) {
            header_end = pos;
            break;
        }
        if buf.len() > 32_768 {
            return Err("HTTP headers exceeded limit".to_string());
        }
    }

    let header_str = String::from_utf8_lossy(&buf[..header_end]);
    let mut lines = header_str.split("\r\n");
    let request_line = lines.next().ok_or("Missing HTTP request line")?;
    let mut parts = request_line.split_whitespace();
    let method = parts.next().ok_or("Missing HTTP method")?.to_string();
    let raw_target = parts.next().ok_or("Missing HTTP path")?;
    let path = raw_target
        .split('?')
        .next()
        .unwrap_or(raw_target)
        .to_string();

    let mut content_length: usize = 0;
    let mut authorization: Option<String> = None;

    for line in lines {
        if let Some((name, val)) = line.split_once(':') {
            let key = name.trim().to_ascii_lowercase();
            let value = val.trim();
            if key == "content-length" {
                content_length = value
                    .parse::<usize>()
                    .map_err(|_| "Invalid Content-Length header".to_string())?;
            } else if key == "authorization" {
                authorization = Some(value.to_string());
            }
        }
    }

    if content_length > MAX_BODY_BYTES {
        return Err("Request body too large".to_string());
    }

    let body_start = header_end + 4;
    let mut body = if buf.len() > body_start {
        buf[body_start..].to_vec()
    } else {
        Vec::new()
    };

    while body.len() < content_length {
        let n = tokio::time::timeout(IO_TIMEOUT, stream.read(&mut chunk))
            .await
            .map_err(|_| "Timed out reading HTTP body".to_string())?
            .map_err(|e| format!("Socket body read error: {e}"))?;
        if n == 0 {
            return Err("Unexpected EOF while reading HTTP body".to_string());
        }
        body.extend_from_slice(&chunk[..n]);
    }
    body.truncate(content_length);

    Ok(ParsedHttpRequest {
        method,
        path,
        authorization,
        body,
    })
}

fn find_header_end(buf: &[u8]) -> Option<usize> {
    buf.windows(4).position(|w| w == b"\r\n\r\n")
}

async fn write_json_response(
    stream: &mut TcpStream,
    status_code: u16,
    reason: &str,
    payload: Value,
) {
    let body = serde_json::to_vec(&payload).unwrap_or_else(|_| b"{}".to_vec());
    let headers = format!(
        "HTTP/1.1 {status_code} {reason}\r\nContent-Type: application/json\r\nContent-Length: {}\r\nCache-Control: no-store\r\nConnection: close\r\n\r\n",
        body.len()
    );
    let _ = stream.write_all(headers.as_bytes()).await;
    let _ = stream.write_all(&body).await;
    let _ = stream.flush().await;
}

fn error_response(
    status: u16,
    reason: &'static str,
    code: &'static str,
    message: impl Into<String>,
) -> (u16, &'static str, Value) {
    let envelope = BridgeErrorEnvelope {
        error: BridgeErrorDetail {
            code,
            message: message.into(),
        },
    };
    (
        status,
        reason,
        serde_json::to_value(envelope).unwrap_or_else(|_| json!({"error": {"code": code}})),
    )
}

fn map_platform_error(err: PlatformError) -> (u16, &'static str, Value) {
    match err {
        PlatformError::DisallowedApplication(msg) => error_response(
            403,
            "Forbidden",
            "unsupported_application",
            format!("Application '{msg}' is not on Ivy's permitted allowlist"),
        ),
        PlatformError::PermissionDenied(msg) => {
            error_response(403, "Forbidden", "permission_denied", msg)
        }
        PlatformError::ElementNotFound(msg) => {
            error_response(404, "Not Found", "element_not_found", msg)
        }
        PlatformError::AutomationUnavailable(msg) => {
            error_response(501, "Not Implemented", "capability_unavailable", msg)
        }
        PlatformError::LaunchFailed(msg) | PlatformError::ExecutionFailed(msg) => {
            error_response(500, "Internal Server Error", "tool_execution_failed", msg)
        }
    }
}

async fn handle_connection(
    mut stream: TcpStream,
    platform: Arc<dyn PlatformBackend>,
    permissions: Arc<PermissionRegistry>,
    expected_token: &str,
) {
    let req = match read_http_request(&mut stream).await {
        Ok(req) => req,
        Err(msg) => {
            let (s, r, body) = error_response(400, "Bad Request", "validation_error", msg);
            write_json_response(&mut stream, s, r, body).await;
            return;
        }
    };

    let provided_token = req
        .authorization
        .as_deref()
        .and_then(|v| {
            v.strip_prefix("Bearer ")
                .or_else(|| v.strip_prefix("bearer "))
        })
        .unwrap_or("");

    if !constant_time_eq(provided_token.as_bytes(), expected_token.as_bytes()) {
        let (s, r, body) = error_response(
            401,
            "Unauthorized",
            "unauthorized",
            "Invalid or missing host bridge bearer token",
        );
        write_json_response(&mut stream, s, r, body).await;
        return;
    }

    let (status, reason, payload) = route_request(req, platform, permissions).await;
    write_json_response(&mut stream, status, reason, payload).await;
}

fn check_active_safety(
    permissions: &PermissionRegistry,
    required_scopes: &[PermissionScope],
    require_all: bool,
) -> Result<(), (u16, &'static str, Value)> {
    if permissions.is_emergency_stop_active() {
        return Err(error_response(
            423,
            "Locked",
            "emergency_stop",
            "Emergency stop is active; all desktop automation is halted.",
        ));
    }

    if required_scopes.is_empty() {
        return Ok(());
    }

    let allowed = if require_all {
        required_scopes
            .iter()
            .all(|s| permissions.is_scope_permitted(*s))
    } else {
        required_scopes
            .iter()
            .any(|s| permissions.is_scope_permitted(*s))
    };

    if !allowed {
        return Err(error_response(
            403,
            "Forbidden",
            "permission_denied",
            format!(
                "Required host permission scope(s) {:?} are not granted and enabled.",
                required_scopes
            ),
        ));
    }

    Ok(())
}

fn serialize_result<T: Serialize>(res: Result<T, PlatformError>) -> (u16, &'static str, Value) {
    match res {
        Ok(val) => match serde_json::to_value(val) {
            Ok(v) => (200, "OK", v),
            Err(e) => error_response(
                500,
                "Internal Server Error",
                "internal_error",
                e.to_string(),
            ),
        },
        Err(err) => map_platform_error(err),
    }
}

async fn run_blocking<F, T>(f: F) -> (u16, &'static str, Value)
where
    F: FnOnce() -> Result<T, PlatformError> + Send + 'static,
    T: Serialize + Send + 'static,
{
    match tokio::task::spawn_blocking(f).await {
        Ok(result) => serialize_result(result),
        Err(err) => error_response(
            500,
            "Internal Server Error",
            "internal_error",
            format!("Platform worker task failed: {err}"),
        ),
    }
}

async fn route_request(
    req: ParsedHttpRequest,
    platform: Arc<dyn PlatformBackend>,
    permissions: Arc<PermissionRegistry>,
) -> (u16, &'static str, Value) {
    match (req.method.as_str(), req.path.as_str()) {
        ("GET", "/host/v1/health") => {
            let cap = platform.desktop_automation_capability();
            (
                200,
                "OK",
                json!({
                    "status": "ok",
                    "emergency_stop_active": permissions.is_emergency_stop_active(),
                    "capability": cap,
                }),
            )
        }
        ("GET", "/host/v1/permissions") => (
            200,
            "OK",
            serde_json::to_value(permissions.snapshot()).unwrap_or_else(|_| json!({})),
        ),
        ("GET", "/host/v1/windows") => {
            if let Err(resp) = check_active_safety(
                &permissions,
                &[
                    PermissionScope::Accessibility,
                    PermissionScope::DesktopAutomation,
                    PermissionScope::ScreenObservation,
                ],
                false,
            ) {
                return resp;
            }
            run_blocking(move || platform.list_windows()).await
        }
        ("GET", "/host/v1/windows/active") => {
            if let Err(resp) = check_active_safety(
                &permissions,
                &[
                    PermissionScope::Accessibility,
                    PermissionScope::DesktopAutomation,
                    PermissionScope::ScreenObservation,
                ],
                false,
            ) {
                return resp;
            }
            run_blocking(move || platform.active_window()).await
        }
        ("POST", "/host/v1/windows/focus") => {
            if let Err(resp) = check_active_safety(
                &permissions,
                &[
                    PermissionScope::Accessibility,
                    PermissionScope::DesktopAutomation,
                ],
                false,
            ) {
                return resp;
            }
            let payload: FocusWindowRequest = match serde_json::from_slice(&req.body) {
                Ok(v) => v,
                Err(e) => {
                    return error_response(400, "Bad Request", "validation_error", e.to_string())
                }
            };
            run_blocking(move || platform.focus_window(&payload.app_name_or_id)).await
        }
        ("POST", "/host/v1/apps/open") => {
            if let Err(resp) =
                check_active_safety(&permissions, &[PermissionScope::ApplicationLaunch], true)
            {
                return resp;
            }
            let payload: AppRequest = match serde_json::from_slice(&req.body) {
                Ok(v) => v,
                Err(e) => {
                    return error_response(400, "Bad Request", "validation_error", e.to_string())
                }
            };
            run_blocking(move || platform.launch_allowed_application(&payload.app_id)).await
        }
        ("POST", "/host/v1/apps/close") => {
            if let Err(resp) =
                check_active_safety(&permissions, &[PermissionScope::ApplicationLaunch], true)
            {
                return resp;
            }
            let payload: AppRequest = match serde_json::from_slice(&req.body) {
                Ok(v) => v,
                Err(e) => {
                    return error_response(400, "Bad Request", "validation_error", e.to_string())
                }
            };
            run_blocking(move || platform.close_allowed_application(&payload.app_id)).await
        }
        ("POST", "/host/v1/screen/capture") => {
            if let Err(resp) =
                check_active_safety(&permissions, &[PermissionScope::ScreenObservation], true)
            {
                return resp;
            }
            run_blocking(move || platform.capture_screen()).await
        }
        ("POST", "/host/v1/elements/find") => {
            if let Err(resp) =
                check_active_safety(&permissions, &[PermissionScope::Accessibility], true)
            {
                return resp;
            }
            let payload: ElementQueryDto = match serde_json::from_slice(&req.body) {
                Ok(v) => v,
                Err(e) => {
                    return error_response(400, "Bad Request", "validation_error", e.to_string())
                }
            };
            run_blocking(move || platform.inspect_ui_elements(&payload)).await
        }
        ("POST", "/host/v1/elements/click") => {
            if let Err(resp) = check_active_safety(
                &permissions,
                &[
                    PermissionScope::Accessibility,
                    PermissionScope::DesktopAutomation,
                ],
                true,
            ) {
                return resp;
            }
            let payload: ElementQueryDto = match serde_json::from_slice(&req.body) {
                Ok(v) => v,
                Err(e) => {
                    return error_response(400, "Bad Request", "validation_error", e.to_string())
                }
            };
            run_blocking(move || platform.click_ui_element(&payload)).await
        }
        ("POST", "/host/v1/input/type") => {
            if let Err(resp) =
                check_active_safety(&permissions, &[PermissionScope::DesktopAutomation], true)
            {
                return resp;
            }
            let payload: TypeTextRequest = match serde_json::from_slice(&req.body) {
                Ok(v) => v,
                Err(e) => {
                    return error_response(400, "Bad Request", "validation_error", e.to_string())
                }
            };
            run_blocking(move || {
                platform.type_text_into_focused(&payload.text)?;
                Ok(json!({ "typed": true, "char_count": payload.text.chars().count() }))
            })
            .await
        }
        ("POST", "/host/v1/input/hotkey") => {
            if let Err(resp) =
                check_active_safety(&permissions, &[PermissionScope::DesktopAutomation], true)
            {
                return resp;
            }
            let payload: HotkeyRequest = match serde_json::from_slice(&req.body) {
                Ok(v) => v,
                Err(e) => {
                    return error_response(400, "Bad Request", "validation_error", e.to_string())
                }
            };
            run_blocking(move || {
                platform.press_shortcut_key(&payload.key, &payload.modifiers)?;
                Ok(json!({
                    "pressed": true,
                    "key": payload.key,
                    "modifiers": payload.modifiers
                }))
            })
            .await
        }
        ("POST", "/host/v1/input/mouse") => {
            if let Err(resp) =
                check_active_safety(&permissions, &[PermissionScope::DesktopAutomation], true)
            {
                return resp;
            }
            let payload: MouseActionDto = match serde_json::from_slice(&req.body) {
                Ok(v) => v,
                Err(e) => {
                    return error_response(400, "Bad Request", "validation_error", e.to_string())
                }
            };
            run_blocking(move || {
                platform.perform_mouse_action(&payload)?;
                Ok(json!({
                    "performed": true,
                    "action": payload.action,
                    "x": payload.x,
                    "y": payload.y
                }))
            })
            .await
        }
        _ => error_response(
            404,
            "Not Found",
            "not_found",
            format!("Unknown host bridge route: {} {}", req.method, req.path),
        ),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::platform::create_platform_backend;

    #[tokio::test]
    async fn bridge_enforces_bearer_auth_emergency_stop_and_permissions() {
        let platform = create_platform_backend();
        let permissions = Arc::new(PermissionRegistry::new(platform.platform()));

        let mut bridge = start_host_bridge(platform, permissions.clone())
            .await
            .expect("host bridge starts");
        let client = reqwest::Client::new();

        // 1. Unauthenticated health check rejected.
        let unauth = client
            .get(format!("{}/host/v1/health", bridge.base_url))
            .send()
            .await
            .expect("send unauth");
        assert_eq!(unauth.status().as_u16(), 401);

        // 2. Authenticated health check succeeds.
        let ok_health = client
            .get(format!("{}/host/v1/health", bridge.base_url))
            .bearer_auth(&bridge.token)
            .send()
            .await
            .expect("send auth health");
        assert_eq!(ok_health.status().as_u16(), 200);

        // 3. Emergency stop blocks app launch with 423 Locked.
        permissions.trigger_emergency_stop("bridge test stop");
        let stopped = client
            .post(format!("{}/host/v1/apps/open", bridge.base_url))
            .bearer_auth(&bridge.token)
            .json(&json!({ "app_id": "terminal" }))
            .send()
            .await
            .expect("send during stop");
        assert_eq!(stopped.status().as_u16(), 423);
        permissions.reset_emergency_stop();

        // 4. Disabling ApplicationLaunch blocks request with 403 Forbidden.
        permissions.set_user_enabled(PermissionScope::ApplicationLaunch, false);
        let disabled = client
            .post(format!("{}/host/v1/apps/open", bridge.base_url))
            .bearer_auth(&bridge.token)
            .json(&json!({ "app_id": "calculator" }))
            .send()
            .await
            .expect("send while disabled");
        assert_eq!(disabled.status().as_u16(), 403);
        permissions.set_user_enabled(PermissionScope::ApplicationLaunch, true);

        // 5. Unknown/disallowed app rejected safely (never launches shell).
        let disallowed = client
            .post(format!("{}/host/v1/apps/open", bridge.base_url))
            .bearer_auth(&bridge.token)
            .json(&json!({ "app_id": "bash" }))
            .send()
            .await
            .expect("send disallowed app");
        assert_eq!(disallowed.status().as_u16(), 403);
        let body: Value = disallowed.json().await.expect("parse error");
        #[cfg(any(target_os = "macos", target_os = "windows"))]
        assert_eq!(body["error"]["code"], "unsupported_application");
        #[cfg(not(any(target_os = "macos", target_os = "windows")))]
        assert_eq!(body["error"]["code"], "permission_denied");

        bridge.shutdown().await;
    }
}
