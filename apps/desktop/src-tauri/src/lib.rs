pub mod audio;
pub mod commands;
pub mod permissions;
pub mod platform;
pub mod runtime;
pub mod security;

use std::path::PathBuf;
use std::sync::Arc;
use std::time::Duration;

use tauri::{Emitter, Manager, RunEvent};
use tokio::sync::Mutex;
use tracing_subscriber::EnvFilter;

use crate::audio::AudioPipelineBridge;
use crate::permissions::PermissionRegistry;
use crate::platform::bridge::{start_host_bridge, HostBridgeHandle};
use crate::platform::{create_platform_backend, PlatformBackend};
use crate::runtime::client::stream_task_events;
use crate::runtime::{default_sqlite_path, resolve_launcher_config, RuntimeSupervisor};
use crate::security::keychain::{collect_provider_secrets, OsKeyringStore, SecretStore};

pub struct AppState {
    pub platform: Arc<dyn PlatformBackend>,
    pub supervisor: Arc<RuntimeSupervisor>,
    pub permissions: Arc<PermissionRegistry>,
    pub secret_store: Arc<dyn SecretStore>,
    pub audio: Arc<AudioPipelineBridge>,
    pub sqlite_path: PathBuf,
    pub host_bridge_url: Option<String>,
    pub host_bridge_token: Option<String>,
    pub host_bridge: Arc<Mutex<Option<HostBridgeHandle>>>,
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let filter = EnvFilter::try_from_default_env().unwrap_or_else(|_| EnvFilter::new("info"));
    let _ = tracing_subscriber::fmt().with_env_filter(filter).try_init();

    let platform = create_platform_backend();
    let supervisor = Arc::new(RuntimeSupervisor::new(platform.clone()));
    let permissions = Arc::new(PermissionRegistry::new(platform.platform()));
    let secret_store: Arc<dyn SecretStore> = Arc::new(OsKeyringStore);
    let audio = Arc::new(AudioPipelineBridge::new());

    let app = tauri::Builder::default()
        .setup(move |app| {
            let app_data_dir = app.path().app_data_dir().ok();
            let sqlite_path = default_sqlite_path(app_data_dir.as_deref());

            let bridge_result = tauri::async_runtime::block_on(start_host_bridge(
                platform.clone(),
                permissions.clone(),
            ));
            let (host_bridge_url, host_bridge_token, host_bridge_slot) = match bridge_result {
                Ok(handle) => {
                    tracing::info!(url = %handle.base_url, "Host automation bridge listening");
                    (
                        Some(handle.base_url.clone()),
                        Some(handle.token.clone()),
                        Arc::new(Mutex::new(Some(handle))),
                    )
                }
                Err(err) => {
                    tracing::error!(error = %err, "Failed to start host automation bridge");
                    (None, None, Arc::new(Mutex::new(None)))
                }
            };

            let state = AppState {
                platform: platform.clone(),
                supervisor: supervisor.clone(),
                permissions: permissions.clone(),
                secret_store: secret_store.clone(),
                audio: audio.clone(),
                sqlite_path: sqlite_path.clone(),
                host_bridge_url: host_bridge_url.clone(),
                host_bridge_token: host_bridge_token.clone(),
                host_bridge: host_bridge_slot,
            };
            app.manage(state);

            let handle = app.handle().clone();
            let sup_for_boot = supervisor.clone();
            let perms_for_boot = permissions.clone();
            let secrets_for_boot = secret_store.clone();
            let audio_for_levels = audio.clone();
            let handle_for_levels = handle.clone();
            let mut level_shutdown_rx = supervisor.shutdown_signal();
            tauri::async_runtime::spawn(async move {
                let mut tick = tokio::time::interval(Duration::from_millis(33));
                let mut was_nonzero = false;
                loop {
                    tokio::select! {
                        _ = level_shutdown_rx.changed() => {
                            if *level_shutdown_rx.borrow() {
                                break;
                            }
                        }
                        _ = tick.tick() => {
                            let level = audio_for_levels.playback_level();
                            let active = level > 0.005;
                            if active || was_nonzero {
                                let _ = handle_for_levels.emit("ivy://avatar-audio-level", level);
                                was_nonzero = active;
                            }
                        }
                    }
                }
            });
            let db_path_for_boot = sqlite_path;

            tauri::async_runtime::spawn(async move {
                match resolve_launcher_config(db_path_for_boot)
                    .map(|c| c.with_host_bridge(host_bridge_url.clone(), host_bridge_token.clone()))
                {
                    Ok(config) => {
                        match sup_for_boot.start_with_config(&config).await {
                            Ok(status) => {
                                if let Ok(client) = sup_for_boot.client().await {
                                    if let Ok(secrets) =
                                        collect_provider_secrets(secrets_for_boot.as_ref())
                                    {
                                        let _ = client.sync_providers(&secrets).await;
                                    }
                                    if let Ok(snap_val) =
                                        serde_json::to_value(perms_for_boot.snapshot())
                                    {
                                        let _ = client.sync_permissions(&snap_val).await;
                                    }

                                    // Stream live voice session, transcript, and latency events to WebView.
                                    let voice_ws = client.ws_voice_events_url();
                                    let tok = client.token().to_string();
                                    let cancel_rx = sup_for_boot.shutdown_signal();
                                    let h_events = handle.clone();
                                    tauri::async_runtime::spawn(async move {
                                        let _ = stream_task_events(
                                            voice_ws,
                                            tok,
                                            cancel_rx,
                                            move |ev| {
                                                let _ = h_events.emit("ivy://runtime-event", ev);
                                            },
                                        )
                                        .await;
                                    });
                                }
                                let _ = handle.emit("ivy://runtime-health", &status);
                            }
                            Err(err) => {
                                tracing::error!(error = %err, "Initial Python sidecar startup failed");
                                let status = sup_for_boot
                                    .status(perms_for_boot.is_emergency_stop_active())
                                    .await;
                                let _ = handle.emit("ivy://runtime-health", &status);
                            }
                        }

                        // Background health monitor with bounded restart policy.
                        let mut shutdown_rx = sup_for_boot.shutdown_signal();
                        let mut interval = tokio::time::interval(Duration::from_secs(10));
                        interval.tick().await;
                        loop {
                            tokio::select! {
                                _ = shutdown_rx.changed() => {
                                    if *shutdown_rx.borrow() {
                                        break;
                                    }
                                }
                                _ = interval.tick() => {
                                    match sup_for_boot.check_health_and_maybe_recover(&config).await {
                                        Ok(status) => {
                                            let _ = handle.emit("ivy://runtime-health", &status);
                                        }
                                        Err(err) => {
                                            tracing::error!(error = %err, "Sidecar recovery halted");
                                            let status = sup_for_boot
                                                .status(perms_for_boot.is_emergency_stop_active())
                                                .await;
                                            let _ = handle.emit("ivy://runtime-health", &status);
                                            break;
                                        }
                                    }
                                }
                            }
                        }
                    }
                    Err(err) => {
                        tracing::error!(error = %err, "Failed to resolve Python sidecar launcher config");
                    }
                }
            });

            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            commands::get_runtime_status,
            commands::restart_sidecar,
            commands::get_permission_snapshot,
            commands::get_capabilities,
            commands::create_task,
            commands::list_tasks,
            commands::get_task,
            commands::cancel_task,
            commands::submit_task_approval,
            commands::get_provider_key_status,
            commands::set_provider_key,
            commands::delete_provider_key,
            commands::launch_allowed_application,
            commands::get_desktop_automation_capability,
            commands::trigger_emergency_stop,
            commands::reset_emergency_stop,
            commands::set_permission_enabled,
            commands::open_os_permission_settings,
            commands::list_tools,
            commands::execute_tool,
            commands::get_audio_devices,
            commands::get_voice_session,
            commands::get_voice_metrics,
            commands::configure_voice_session,
            commands::start_voice_session,
            commands::stop_voice_session,
            commands::set_voice_muted,
            commands::interrupt_voice,
            commands::submit_voice_text_turn,
            commands::clear_voice_transcripts,
        ])
        .build(tauri::generate_context!())
        .expect("error while building Ivy Tauri desktop application");

    app.run(|app_handle, event| {
        if matches!(event, RunEvent::Exit | RunEvent::ExitRequested { .. }) {
            let state = app_handle.state::<AppState>();
            tauri::async_runtime::block_on(async {
                state.audio.stop_duplex().await;
                state.supervisor.shutdown().await;
                if let Some(mut bridge) = state.host_bridge.lock().await.take() {
                    bridge.shutdown().await;
                }
            });
        }
    });
}
