use serde_json::Value;
use tauri::{AppHandle, Emitter, State};

use crate::permissions::PermissionSnapshot;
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
    let config = resolve_launcher_config(state.sqlite_path.clone()).map_err(|e| e.to_string())?;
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
    let snapshot = state.permissions.trigger_emergency_stop(effective);

    if let Ok(client) = state.supervisor.client().await {
        let _ = client.trigger_emergency_stop(effective).await;
    }

    Ok(snapshot)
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
