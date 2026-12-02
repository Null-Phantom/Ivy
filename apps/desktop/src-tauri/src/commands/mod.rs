use serde_json::Value;
use tauri::{AppHandle, Emitter, State};

use crate::audio::{list_audio_devices, AudioDeviceDto};
use crate::permissions::{PermissionScope, PermissionSnapshot};
use crate::platform::{DesktopAutomationCapability, LaunchOutcome};
use crate::runtime::client::stream_task_events;
use crate::runtime::{resolve_launcher_config, RuntimeStatus};
use crate::security::keychain::{
    collect_provider_secrets, list_provider_statuses, ProviderKeyStatus,
};
use crate::AppState;

#[tauri::command]
pub async fn get_runtime_status(state: State<'_, AppState>) -> Result<RuntimeStatus, String> {
    let emergency = state.permissions.is_emergency_stop_active();
    Ok(state.supervisor.status(emergency).await)
}

#[tauri::command]
pub async fn restart_sidecar(
    app: AppHandle,
    state: State<'_, AppState>,
) -> Result<RuntimeStatus, String> {
    state.supervisor.reset_restart_policy().await;
    let config = resolve_launcher_config(state.sqlite_path.clone())
        .map_err(|e| e.to_string())?
        .with_host_bridge(
            state.host_bridge_url.clone(),
            state.host_bridge_token.clone(),
        );
    let status = state
        .supervisor
        .start_with_config(&config)
        .await
        .map_err(|e| e.to_string())?;

    if let Ok(client) = state.supervisor.client().await {
        if let Ok(secrets) = collect_provider_secrets(state.secret_store.as_ref()) {
            let _ = client.sync_providers(&secrets).await;
        }
        let snap = state.permissions.snapshot();
        if let Ok(val) = serde_json::to_value(&snap) {
            let _ = client.sync_permissions(&val).await;
        }
    }

    let _ = app.emit("ivy://runtime-health", &status);
    Ok(status)
}

#[tauri::command]
pub async fn get_permission_snapshot(
    state: State<'_, AppState>,
) -> Result<PermissionSnapshot, String> {
    let snapshot = state.permissions.snapshot();
    if let Ok(client) = state.supervisor.client().await {
        if let Ok(val) = serde_json::to_value(&snapshot) {
            let _ = client.sync_permissions(&val).await;
        }
    }
    Ok(snapshot)
}

#[tauri::command]
pub async fn get_capabilities(state: State<'_, AppState>) -> Result<Value, String> {
    let client = state.supervisor.client().await.map_err(|e| e.to_string())?;
    client.capabilities().await.map_err(|e| e.to_string())
}

#[tauri::command]
pub async fn create_task(
    app: AppHandle,
    prompt: String,
    locale: String,
    priority: Option<String>,
    require_approval: Option<bool>,
    state: State<'_, AppState>,
) -> Result<Value, String> {
    let client = state.supervisor.client().await.map_err(|e| e.to_string())?;

    let payload = serde_json::json!({
        "schema_version": "1.0.0",
        "prompt": prompt,
        "locale": locale,
        "priority": priority.unwrap_or_else(|| "normal".to_string()),
        "session_id": null
    });

    let task = client
        .create_task(&payload, require_approval.unwrap_or(false))
        .await
        .map_err(|e| e.to_string())?;

    if let Some(task_id) = task
        .get("task_id")
        .and_then(|v| v.as_str())
        .map(str::to_string)
    {
        let ws_url = client.ws_task_events_url(&task_id);
        let token = client.token().to_string();
        let cancel_rx = state.supervisor.shutdown_signal();
        let app_clone = app.clone();
        tauri::async_runtime::spawn(async move {
            let res = stream_task_events(ws_url, token, cancel_rx, |event_val| {
                let _ = app_clone.emit("ivy://runtime-event", event_val);
            })
            .await;
            if let Err(err) = res {
                tracing::warn!(task_id = %task_id, error = %err, "Task WebSocket forwarder ended with error");
            }
        });
    }

    Ok(task)
}

#[tauri::command]
pub async fn list_tasks(state: State<'_, AppState>) -> Result<Value, String> {
    let client = state.supervisor.client().await.map_err(|e| e.to_string())?;
    client.list_tasks().await.map_err(|e| e.to_string())
}

#[tauri::command]
pub async fn get_task(task_id: String, state: State<'_, AppState>) -> Result<Value, String> {
    let client = state.supervisor.client().await.map_err(|e| e.to_string())?;
    client.get_task(&task_id).await.map_err(|e| e.to_string())
}

#[tauri::command]
pub async fn cancel_task(
    task_id: String,
    reason: Option<String>,
    state: State<'_, AppState>,
) -> Result<Value, String> {
    let client = state.supervisor.client().await.map_err(|e| e.to_string())?;
    client
        .cancel_task(&task_id, reason.as_deref().unwrap_or("Cancelled by user"))
        .await
        .map_err(|e| e.to_string())
}

#[tauri::command]
pub async fn submit_task_approval(
    task_id: String,
    approval_id: String,
    outcome: String,
    reason: Option<String>,
    state: State<'_, AppState>,
) -> Result<Value, String> {
    let client = state.supervisor.client().await.map_err(|e| e.to_string())?;

    let decision = serde_json::json!({
        "schema_version": "1.0.0",
        "approval_id": approval_id,
        "outcome": outcome,
        "decided_by": "user",
        "reason": reason,
        "decided_at": crate::platform::utc_now_rfc3339()
    });

    client
        .submit_approval(&task_id, &decision)
        .await
        .map_err(|e| e.to_string())
}

#[tauri::command]
pub fn get_provider_key_status(
    state: State<'_, AppState>,
) -> Result<Vec<ProviderKeyStatus>, String> {
    list_provider_statuses(state.secret_store.as_ref()).map_err(|e| e.to_string())
}

#[tauri::command]
pub async fn set_provider_key(
    provider: String,
    api_key: String,
    state: State<'_, AppState>,
) -> Result<Vec<ProviderKeyStatus>, String> {
    state
        .secret_store
        .set_secret(&provider, &api_key)
        .map_err(|e| e.to_string())?;

    if let Ok(client) = state.supervisor.client().await {
        if let Ok(secrets) = collect_provider_secrets(state.secret_store.as_ref()) {
            let _ = client.sync_providers(&secrets).await;
        }
    }

    list_provider_statuses(state.secret_store.as_ref()).map_err(|e| e.to_string())
}

#[tauri::command]
pub async fn delete_provider_key(
    provider: String,
    state: State<'_, AppState>,
) -> Result<Vec<ProviderKeyStatus>, String> {
    state
        .secret_store
        .delete_secret(&provider)
        .map_err(|e| e.to_string())?;

    if let Ok(client) = state.supervisor.client().await {
        if let Ok(secrets) = collect_provider_secrets(state.secret_store.as_ref()) {
            let _ = client.sync_providers(&secrets).await;
        }
    }

    list_provider_statuses(state.secret_store.as_ref()).map_err(|e| e.to_string())
}

#[tauri::command]
pub fn launch_allowed_application(
    app_id: String,
    state: State<'_, AppState>,
) -> Result<LaunchOutcome, String> {
    if state.permissions.is_emergency_stop_active() {
        return Err("Emergency stop is active; application launching is suspended.".to_string());
    }
    state
        .platform
        .launch_allowed_application(&app_id)
        .map_err(|e| e.to_string())
}

#[tauri::command]
pub fn get_desktop_automation_capability(
    state: State<'_, AppState>,
) -> DesktopAutomationCapability {
    state.platform.desktop_automation_capability()
}

#[tauri::command]
pub async fn trigger_emergency_stop(
    reason: String,
    state: State<'_, AppState>,
) -> Result<PermissionSnapshot, String> {
    let trimmed = reason.trim();
    let effective = if trimmed.is_empty() {
        "Emergency stop triggered by user"
    } else {
        trimmed
    };
    tracing::warn!(reason = effective, "Emergency stop triggered");
    state.audio.set_muted(true);
    let snapshot = state.permissions.trigger_emergency_stop(effective);

    if let Ok(client) = state.supervisor.client().await {
        let _ = client.trigger_emergency_stop(effective).await;
    }

    Ok(snapshot)
}

#[tauri::command]
pub fn get_audio_devices() -> Vec<AudioDeviceDto> {
    list_audio_devices()
}

#[tauri::command]
pub async fn get_voice_session(state: State<'_, AppState>) -> Result<Value, String> {
    let client = state.supervisor.client().await.map_err(|e| e.to_string())?;
    client.voice_session().await.map_err(|e| e.to_string())
}

#[tauri::command]
pub async fn get_voice_metrics(state: State<'_, AppState>) -> Result<Value, String> {
    let client = state.supervisor.client().await.map_err(|e| e.to_string())?;
    client.voice_metrics().await.map_err(|e| e.to_string())
}

#[tauri::command]
pub async fn configure_voice_session(
    payload: Value,
    state: State<'_, AppState>,
) -> Result<Value, String> {
    if let Some(vol) = payload.get("volume").and_then(|v| v.as_u64()) {
        state.audio.set_volume(vol.min(100) as u8);
    }
    let client = state.supervisor.client().await.map_err(|e| e.to_string())?;
    client
        .configure_voice(&payload)
        .await
        .map_err(|e| e.to_string())
}

#[tauri::command]
pub async fn start_voice_session(
    wake_listening: bool,
    input_device_id: Option<String>,
    output_device_id: Option<String>,
    state: State<'_, AppState>,
) -> Result<Value, String> {
    if state.permissions.is_emergency_stop_active() {
        return Err("Emergency stop is active; cannot start voice capture.".to_string());
    }
    let client = state.supervisor.client().await.map_err(|e| e.to_string())?;
    let session = client
        .start_voice(wake_listening)
        .await
        .map_err(|e| e.to_string())?;
    let _ = state
        .audio
        .start_duplex(
            client.ws_voice_audio_url(),
            client.token().to_string(),
            input_device_id,
            output_device_id,
        )
        .await;
    Ok(session)
}

#[tauri::command]
pub async fn stop_voice_session(state: State<'_, AppState>) -> Result<Value, String> {
    state.audio.stop_duplex().await;
    let client = state.supervisor.client().await.map_err(|e| e.to_string())?;
    client.stop_voice().await.map_err(|e| e.to_string())
}

#[tauri::command]
pub async fn set_voice_muted(muted: bool, state: State<'_, AppState>) -> Result<Value, String> {
    state.audio.set_muted(muted);
    let client = state.supervisor.client().await.map_err(|e| e.to_string())?;
    client.mute_voice(muted).await.map_err(|e| e.to_string())
}

#[tauri::command]
pub async fn interrupt_voice(
    reason: Option<String>,
    state: State<'_, AppState>,
) -> Result<Value, String> {
    state.audio.flush_playback();
    let client = state.supervisor.client().await.map_err(|e| e.to_string())?;
    client
        .interrupt_voice(reason.as_deref().unwrap_or("User interrupted voice output"))
        .await
        .map_err(|e| e.to_string())
}

#[tauri::command]
pub async fn submit_voice_text_turn(
    text: String,
    state: State<'_, AppState>,
) -> Result<Value, String> {
    let client = state.supervisor.client().await.map_err(|e| e.to_string())?;
    client
        .voice_text_turn(&text)
        .await
        .map_err(|e| e.to_string())
}

#[tauri::command]
pub async fn clear_voice_transcripts(state: State<'_, AppState>) -> Result<Value, String> {
    let client = state.supervisor.client().await.map_err(|e| e.to_string())?;
    client
        .clear_voice_transcripts()
        .await
        .map_err(|e| e.to_string())
}

#[tauri::command]
pub async fn reset_emergency_stop(
    state: State<'_, AppState>,
) -> Result<PermissionSnapshot, String> {
    tracing::info!("Emergency stop cleared by user");
    let snapshot = state.permissions.reset_emergency_stop();

    if let Ok(client) = state.supervisor.client().await {
        let _ = client.reset_emergency_stop().await;
    }

    Ok(snapshot)
}

#[tauri::command]
pub async fn set_permission_enabled(
    scope: PermissionScope,
    enabled: bool,
    state: State<'_, AppState>,
) -> Result<PermissionSnapshot, String> {
    let snapshot = state.permissions.set_user_enabled(scope, enabled);
    if let Ok(client) = state.supervisor.client().await {
        if let Ok(val) = serde_json::to_value(&snapshot) {
            let _ = client.sync_permissions(&val).await;
        }
    }
    Ok(snapshot)
}

#[tauri::command]
pub fn open_os_permission_settings(
    scope: PermissionScope,
    state: State<'_, AppState>,
) -> Result<(), String> {
    #[cfg(target_os = "macos")]
    {
        let _ = &state;
        let url = match scope {
            PermissionScope::Accessibility | PermissionScope::DesktopAutomation => {
                "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility"
            }
            PermissionScope::ScreenObservation => {
                "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture"
            }
            PermissionScope::Microphone | PermissionScope::WakeWord => {
                "x-apple.systempreferences:com.apple.preference.security?Privacy_Microphone"
            }
            _ => "x-apple.systempreferences:com.apple.preference.security?Privacy_Automation",
        };
        std::process::Command::new("/usr/bin/open")
            .arg(url)
            .spawn()
            .map_err(|e| format!("Failed to open macOS System Settings: {e}"))?;
        Ok(())
    }
    #[cfg(target_os = "windows")]
    {
        let uri = match scope {
            PermissionScope::Microphone | PermissionScope::WakeWord => {
                "ms-settings:privacy-microphone"
            }
            PermissionScope::FileRead | PermissionScope::FileWrite => {
                "ms-settings:privacy-broadfilesystemaccess"
            }
            _ => "ms-settings:privacy",
        };
        let mut cmd = std::process::Command::new("cmd");
        cmd.args(["/C", "start", "", uri]);
        state.platform.configure_background_command(&mut cmd);
        cmd.spawn()
            .map_err(|e| format!("Failed to open Windows Settings: {e}"))?;
        Ok(())
    }
    #[cfg(not(any(target_os = "macos", target_os = "windows")))]
    {
        let _ = (scope, state);
        Err("OS permission deep-links target Windows and macOS only.".to_string())
    }
}

#[tauri::command]
pub async fn list_tools(state: State<'_, AppState>) -> Result<Value, String> {
    let client = state.supervisor.client().await.map_err(|e| e.to_string())?;
    client.list_tools().await.map_err(|e| e.to_string())
}

#[tauri::command]
pub async fn execute_tool(
    tool_name: String,
    arguments: Value,
    task_id: Option<String>,
    approval_granted: Option<bool>,
    idempotency_key: Option<String>,
    state: State<'_, AppState>,
) -> Result<Value, String> {
    if state.permissions.is_emergency_stop_active() {
        return Err("Emergency stop is active; cannot execute tools.".to_string());
    }
    let client = state.supervisor.client().await.map_err(|e| e.to_string())?;
    let payload = serde_json::json!({
        "tool_name": tool_name,
        "arguments": arguments,
        "task_id": task_id,
        "approval_granted": approval_granted.unwrap_or(false),
        "idempotency_key": idempotency_key,
    });
    client
        .execute_tool(&payload)
        .await
        .map_err(|e| e.to_string())
}
