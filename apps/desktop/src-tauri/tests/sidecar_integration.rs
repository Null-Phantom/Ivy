use std::time::Duration;

use ivy_desktop_lib::platform::create_platform_backend;
use ivy_desktop_lib::runtime::client::stream_task_events;
use ivy_desktop_lib::runtime::{resolve_launcher_config, RuntimeSupervisor, SidecarLifecycleState};
use reqwest::StatusCode;
use tokio::sync::watch;

#[tokio::test]
async fn spawns_authenticates_streams_and_cleanly_shuts_down_python_sidecar() {
    let temp_db = std::env::temp_dir().join(format!("ivy-sidecar-it-{}.db", uuid::Uuid::new_v4()));

    let config = resolve_launcher_config(temp_db.clone())
        .expect("Python 3.12 agent-runtime venv must exist for integration test");

    let platform = create_platform_backend();
    let supervisor = RuntimeSupervisor::new(platform);

    let status = supervisor
        .start_with_config(&config)
        .await
        .expect("Python sidecar failed to start");

    assert!(status.running);
    assert_eq!(status.host_bound, "127.0.0.1");
    assert_eq!(status.lifecycle, SidecarLifecycleState::Running);
    assert!(status.port > 0);

    let client = supervisor.client().await.expect("authenticated client");

    // 1. Unauthenticated and invalid-token requests must be rejected with 401.
    assert_eq!(
        client.raw_status_get("/v1/health", None).await.unwrap(),
        StatusCode::UNAUTHORIZED
    );
    assert_eq!(
        client
            .raw_status_get("/v1/health", Some("invalid-token"))
            .await
            .unwrap(),
        StatusCode::UNAUTHORIZED
    );

    // 2. Valid authenticated health & capabilities check.
    let health = client.health().await.expect("health");
    assert_eq!(health.status, "ok");
    assert_eq!(health.host_bound, "127.0.0.1");

    let caps = client.capabilities().await.expect("capabilities");
    assert_eq!(caps["phase"], "phase-2");

    // 3. Create task + receive live WebSocket events over authenticated WS connection.
    let created = client
        .create_task(
            &serde_json::json!({
                "schema_version": "1.0.0",
                "prompt": "Integration test task",
                "locale": "en-IN",
                "priority": "normal",
                "session_id": null
            }),
            false,
        )
        .await
        .expect("create_task");
    let task_id = created["task_id"].as_str().unwrap().to_string();

    let (cancel_tx, cancel_rx) = watch::channel(false);
    let ws_url = client.ws_task_events_url(&task_id);
    let token = client.token().to_string();
    let (evt_tx, mut evt_rx) = tokio::sync::mpsc::channel(16);

    let ws_handle = tokio::spawn(async move {
        stream_task_events(ws_url, token, cancel_rx, move |ev| {
            let _ = evt_tx.try_send(ev);
        })
        .await
    });

    let mut saw_completed = false;
    let deadline = tokio::time::Instant::now() + Duration::from_secs(5);
    while tokio::time::Instant::now() < deadline {
        if let Ok(Some(ev)) = tokio::time::timeout(Duration::from_millis(500), evt_rx.recv()).await
        {
            if ev["payload"]["task"]["status"] == "completed" {
                saw_completed = true;
                break;
            }
        }
    }
    assert!(
        saw_completed,
        "Expected completed task event over WebSocket"
    );
    let _ = cancel_tx.send(true);
    let _ = ws_handle.await;

    // 4. Clean sidecar shutdown.
    supervisor.shutdown().await;
    let stopped = supervisor.status(false).await;
    assert!(!stopped.running);
    assert_eq!(stopped.lifecycle, SidecarLifecycleState::Stopped);

    // Requests after shutdown must fail cleanly because process exited.
    assert!(client.health().await.is_err());

    let _ = std::fs::remove_file(&temp_db);
}
