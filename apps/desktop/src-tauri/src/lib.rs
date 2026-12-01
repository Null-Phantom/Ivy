pub mod commands;
pub mod permissions;
pub mod platform;
pub mod runtime;
pub mod security;

use std::path::PathBuf;
use std::sync::Arc;
use std::time::Duration;

use tauri::{Emitter, Manager, RunEvent};
use tracing_subscriber::EnvFilter;

use crate::permissions::PermissionRegistry;
use crate::platform::{create_platform_backend, PlatformBackend};
use crate::runtime::{default_sqlite_path, resolve_launcher_config, RuntimeSupervisor};
use crate::security::keychain::{collect_provider_secrets, OsKeyringStore, SecretStore};

pub struct AppState {
    pub platform: Arc<dyn PlatformBackend>,
    pub supervisor: Arc<RuntimeSupervisor>,
    pub permissions: Arc<PermissionRegistry>,
    pub secret_store: Arc<dyn SecretStore>,
    pub sqlite_path: PathBuf,
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let filter = EnvFilter::try_from_default_env().unwrap_or_else(|_| EnvFilter::new("info"));
    let _ = tracing_subscriber::fmt().with_env_filter(filter).try_init();

    let platform = create_platform_backend();
    let supervisor = Arc::new(RuntimeSupervisor::new(platform.clone()));
    let permissions = Arc::new(PermissionRegistry::new(platform.platform()));
    let secret_store: Arc<dyn SecretStore> = Arc::new(OsKeyringStore);

    let app = tauri::Builder::default()
        .setup(move |app| {
            let app_data_dir = app.path().app_data_dir().ok();
            let sqlite_path = default_sqlite_path(app_data_dir.as_deref());

            let state = AppState {
                platform: platform.clone(),
                supervisor: supervisor.clone(),
                permissions: permissions.clone(),
                secret_store: secret_store.clone(),
                sqlite_path: sqlite_path.clone(),
            };
            app.manage(state);

            let handle = app.handle().clone();
            let sup_for_boot = supervisor.clone();
            let perms_for_boot = permissions.clone();
            let secrets_for_boot = secret_store.clone();
            let db_path_for_boot = sqlite_path;

            tauri::async_runtime::spawn(async move {
                match resolve_launcher_config(db_path_for_boot) {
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
        ])
        .build(tauri::generate_context!())
        .expect("error while building Ivy Tauri desktop application");

    app.run(|app_handle, event| {
        if matches!(event, RunEvent::Exit | RunEvent::ExitRequested { .. }) {
            let state = app_handle.state::<AppState>();
            tauri::async_runtime::block_on(state.supervisor.shutdown());
        }
    });
}
