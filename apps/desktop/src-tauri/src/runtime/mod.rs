pub mod client;

use std::io::{BufRead, BufReader};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::Arc;
use std::time::{Duration, Instant};

use serde::{Deserialize, Serialize};
use thiserror::Error;
use tokio::sync::{watch, Mutex, RwLock};

use crate::permissions::DesktopPlatform;
use crate::platform::PlatformBackend;
use crate::runtime::client::{RuntimeClientError, RuntimeHealthDto, RuntimeHttpClient};
use crate::security::{generate_ipc_token, SecurityError};

#[derive(Debug, Error)]
pub enum SidecarError {
    #[error("Security bootstrap error: {0}")]
    Security(#[from] SecurityError),
    #[error("Python sidecar executable not found: {0}")]
    MissingExecutable(String),
    #[error("Failed to spawn Python sidecar: {0}")]
    SpawnFailed(String),
    #[error("Sidecar readiness handshake failed: {0}")]
    HandshakeFailed(String),
    #[error("Sidecar health verification failed: {0}")]
    HealthCheckFailed(String),
    #[error("Sidecar restart limit reached")]
    RestartLimitReached,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum SidecarLifecycleState {
    Stopped,
    Starting,
    Running,
    Degraded,
    Stopping,
}

#[derive(Debug, Clone, Serialize)]
pub struct RuntimeStatus {
    pub host_bound: &'static str,
    pub port: u16,
    pub running: bool,
    pub lifecycle: SidecarLifecycleState,
    pub restart_count: usize,
    pub emergency_stop_active: bool,
    pub platform: DesktopPlatform,
    pub arch: &'static str,
    pub phase: &'static str,
    pub note: String,
    pub last_health: Option<RuntimeHealthDto>,
}

#[derive(Debug, Deserialize)]
struct ReadyHandshake {
    event: String,
    host: String,
    port: u16,
    pid: u32,
}

#[derive(Debug, Clone)]
pub struct SidecarLauncherConfig {
    pub program: PathBuf,
    pub args: Vec<String>,
    pub working_dir: Option<PathBuf>,
    pub sqlite_path: PathBuf,
    pub host_bridge_url: Option<String>,
    pub host_bridge_token: Option<String>,
}

impl SidecarLauncherConfig {
    pub fn with_host_bridge(mut self, url: Option<String>, token: Option<String>) -> Self {
        self.host_bridge_url = url;
        self.host_bridge_token = token;
        self
    }
}

/// Bounded restart policy preventing silent infinite restart loops.
#[derive(Debug, Clone)]
pub struct RestartPolicy {
    pub max_restarts: usize,
    pub window: Duration,
    pub base_backoff: Duration,
    attempts: Vec<Instant>,
}

impl RestartPolicy {
    pub fn new(max_restarts: usize, window: Duration, base_backoff: Duration) -> Self {
        Self {
            max_restarts,
            window,
            base_backoff,
            attempts: Vec::new(),
        }
    }

    pub fn record_and_check(&mut self, now: Instant) -> Option<Duration> {
        self.attempts
            .retain(|ts| now.saturating_duration_since(*ts) <= self.window);
        if self.attempts.len() >= self.max_restarts {
            return None;
        }
        let attempt_index = self.attempts.len() as u32;
        self.attempts.push(now);
        Some(self.base_backoff.saturating_mul(2u32.pow(attempt_index)))
    }

    pub fn recent_count(&self) -> usize {
        self.attempts.len()
    }

    pub fn reset(&mut self) {
        self.attempts.clear();
    }
}

impl Default for RestartPolicy {
    fn default() -> Self {
        Self::new(3, Duration::from_secs(60), Duration::from_millis(500))
    }
}

fn find_repo_runtime_dir() -> Option<PathBuf> {
    let mut candidates = Vec::new();
    if let Ok(cwd) = std::env::current_dir() {
        candidates.push(cwd);
    }
    if let Ok(exe) = std::env::current_exe() {
        if let Some(parent) = exe.parent() {
            candidates.push(parent.to_path_buf());
        }
    }
    if let Some(manifest) = option_env!("CARGO_MANIFEST_DIR") {
        candidates.push(PathBuf::from(manifest));
    }

    for start in candidates {
        let mut cursor = Some(start.as_path());
        while let Some(dir) = cursor {
            let candidate = dir.join("services").join("agent-runtime");
            if candidate.join("pyproject.toml").is_file() {
                return Some(candidate);
            }
            cursor = dir.parent();
        }
    }
    None
}

pub fn resolve_launcher_config(
    sqlite_path: PathBuf,
) -> Result<SidecarLauncherConfig, SidecarError> {
    if let Ok(explicit_bin) = std::env::var("IVY_SIDECAR_BIN") {
        let bin_path = PathBuf::from(&explicit_bin);
        if bin_path.is_file() {
            return Ok(SidecarLauncherConfig {
                program: bin_path,
                args: Vec::new(),
                working_dir: None,
                sqlite_path,
                host_bridge_url: None,
                host_bridge_token: None,
            });
        }
        return Err(SidecarError::MissingExecutable(explicit_bin));
    }

    if let Ok(exe) = std::env::current_exe() {
        if let Some(dir) = exe.parent() {
            let bundled_name = if cfg!(windows) {
                "agent-runtime.exe"
            } else {
                "agent-runtime"
            };
            let bundled = dir.join(bundled_name);
            if bundled.is_file() {
                return Ok(SidecarLauncherConfig {
                    program: bundled,
                    args: Vec::new(),
                    working_dir: Some(dir.to_path_buf()),
                    sqlite_path,
                    host_bridge_url: None,
                    host_bridge_token: None,
                });
            }
        }
    }

    if let Some(runtime_dir) = find_repo_runtime_dir() {
        let venv_python = if cfg!(windows) {
            runtime_dir.join(".venv").join("Scripts").join("python.exe")
        } else {
            runtime_dir.join(".venv").join("bin").join("python")
        };

        if venv_python.is_file() {
            return Ok(SidecarLauncherConfig {
                program: venv_python,
                args: vec!["-m".to_string(), "ivy".to_string()],
                working_dir: Some(runtime_dir),
                sqlite_path,
                host_bridge_url: None,
                host_bridge_token: None,
            });
        }

        if let Ok(python_override) = std::env::var("IVY_PYTHON_BIN") {
            let py = PathBuf::from(&python_override);
            if py.is_file() {
                return Ok(SidecarLauncherConfig {
                    program: py,
                    args: vec!["-m".to_string(), "ivy".to_string()],
                    working_dir: Some(runtime_dir),
                    sqlite_path,
                    host_bridge_url: None,
                    host_bridge_token: None,
                });
            }
        }
    }

    Err(SidecarError::MissingExecutable(
        "Could not locate bundled agent-runtime binary or services/agent-runtime/.venv Python interpreter."
            .to_string(),
    ))
}

struct ActiveSidecar {
    child: Child,
    port: u16,
    client: RuntimeHttpClient,
    pid: u32,
}

/// Manages spawning, authenticating, health-monitoring, restarting, and cleanly
/// shutting down the localhost-only Python agent runtime.
pub struct RuntimeSupervisor {
    platform: Arc<dyn PlatformBackend>,
    active: Mutex<Option<ActiveSidecar>>,
    lifecycle: RwLock<SidecarLifecycleState>,
    note: RwLock<String>,
    last_health: RwLock<Option<RuntimeHealthDto>>,
    restart_policy: Mutex<RestartPolicy>,
    shutting_down: RwLock<bool>,
    shutdown_tx: watch::Sender<bool>,
}

impl RuntimeSupervisor {
    pub fn new(platform: Arc<dyn PlatformBackend>) -> Self {
        let (shutdown_tx, _) = watch::channel(false);
        Self {
            platform,
            active: Mutex::new(None),
            lifecycle: RwLock::new(SidecarLifecycleState::Stopped),
            note: RwLock::new("Sidecar not started yet.".to_string()),
            last_health: RwLock::new(None),
            restart_policy: Mutex::new(RestartPolicy::default()),
            shutting_down: RwLock::new(false),
            shutdown_tx,
        }
    }

    pub fn shutdown_signal(&self) -> watch::Receiver<bool> {
        self.shutdown_tx.subscribe()
    }

    pub async fn start_with_config(
        &self,
        config: &SidecarLauncherConfig,
    ) -> Result<RuntimeStatus, SidecarError> {
        *self.shutting_down.write().await = false;
        let _ = self.shutdown_tx.send(false);

        self.stop_existing().await;
        *self.lifecycle.write().await = SidecarLifecycleState::Starting;
        *self.note.write().await = "Starting Python agent runtime on 127.0.0.1...".to_string();

        let token = generate_ipc_token()?;

        let mut cmd = Command::new(&config.program);
        cmd.args(&config.args);
        if let Some(dir) = &config.working_dir {
            cmd.current_dir(dir);
        }
        cmd.env("IVY_RUNTIME_HOST", "127.0.0.1")
            .env("IVY_RUNTIME_PORT", "0")
            .env("IVY_IPC_TOKEN", &token)
            .env("IVY_SQLITE_PATH", &config.sqlite_path)
            .env("PYTHONUNBUFFERED", "1")
            .stdout(Stdio::piped())
            .stderr(Stdio::piped());

        if let (Some(bridge_url), Some(bridge_token)) =
            (&config.host_bridge_url, &config.host_bridge_token)
        {
            cmd.env("IVY_HOST_BRIDGE_URL", bridge_url)
                .env("IVY_HOST_BRIDGE_TOKEN", bridge_token);
        }

        self.platform.configure_background_command(&mut cmd);

        let mut child = cmd.spawn().map_err(|e| {
            let msg = e.to_string();
            tracing::error!(error = %msg, "Failed to spawn Python sidecar");
            SidecarError::SpawnFailed(msg)
        })?;

        if let Some(stderr) = child.stderr.take() {
            std::thread::spawn(move || {
                let reader = BufReader::new(stderr);
                for line in reader.lines().map_while(Result::ok) {
                    tracing::debug!(target: "ivy_sidecar", "{line}");
                }
            });
        }

        let stdout = child.stdout.take().ok_or_else(|| {
            SidecarError::HandshakeFailed("Sidecar stdout pipe unavailable".to_string())
        })?;

        let handshake_result = tokio::time::timeout(
            Duration::from_secs(12),
            tokio::task::spawn_blocking(move || -> Result<ReadyHandshake, String> {
                let mut reader = BufReader::new(stdout);
                let mut line = String::new();
                loop {
                    line.clear();
                    let read = reader.read_line(&mut line).map_err(|e| e.to_string())?;
                    if read == 0 {
                        return Err("Sidecar closed stdout before readiness handshake".to_string());
                    }
                    let trimmed = line.trim();
                    if trimmed.is_empty() {
                        continue;
                    }
                    if let Ok(parsed) = serde_json::from_str::<ReadyHandshake>(trimmed) {
                        if parsed.event == "ready" && parsed.host == "127.0.0.1" && parsed.port > 0
                        {
                            return Ok(parsed);
                        }
                    }
                }
            }),
        )
        .await;

        let ready = match handshake_result {
            Ok(Ok(Ok(handshake))) => handshake,
            Ok(Ok(Err(err))) => {
                let _ = self.platform.terminate_child(&mut child);
                *self.lifecycle.write().await = SidecarLifecycleState::Degraded;
                *self.note.write().await = format!("Sidecar handshake error: {err}");
                return Err(SidecarError::HandshakeFailed(err));
            }
            Ok(Err(join_err)) => {
                let _ = self.platform.terminate_child(&mut child);
                *self.lifecycle.write().await = SidecarLifecycleState::Degraded;
                return Err(SidecarError::HandshakeFailed(join_err.to_string()));
            }
            Err(_) => {
                let _ = self.platform.terminate_child(&mut child);
                *self.lifecycle.write().await = SidecarLifecycleState::Degraded;
                *self.note.write().await =
                    "Sidecar startup timed out after 12s awaiting readiness handshake.".to_string();
                return Err(SidecarError::HandshakeFailed(
                    "Timed out waiting for readiness handshake".to_string(),
                ));
            }
        };

        let client = RuntimeHttpClient::new(ready.port, token)
            .map_err(|e| SidecarError::HealthCheckFailed(e.to_string()))?;

        let health = match client.health().await {
            Ok(h) => h,
            Err(err) => {
                let _ = self.platform.terminate_child(&mut child);
                *self.lifecycle.write().await = SidecarLifecycleState::Degraded;
                *self.note.write().await = format!("Sidecar health check failed: {err}");
                return Err(SidecarError::HealthCheckFailed(err.to_string()));
            }
        };

        *self.active.lock().await = Some(ActiveSidecar {
            child,
            port: ready.port,
            client,
            pid: ready.pid,
        });
        *self.lifecycle.write().await = SidecarLifecycleState::Running;
        *self.last_health.write().await = Some(health);
        *self.note.write().await = format!(
            "Python runtime connected on 127.0.0.1:{} (PID {}).",
            ready.port, ready.pid
        );

        Ok(self.status(false).await)
    }

    pub async fn client(&self) -> Result<RuntimeHttpClient, RuntimeClientError> {
        let guard = self.active.lock().await;
        guard
            .as_ref()
            .map(|a| a.client.clone())
            .ok_or(RuntimeClientError::NotRunning)
    }

    pub async fn check_health_and_maybe_recover(
        &self,
        config: &SidecarLauncherConfig,
    ) -> Result<RuntimeStatus, SidecarError> {
        if *self.shutting_down.read().await {
            return Ok(self.status(false).await);
        }

        let needs_restart = {
            let mut guard = self.active.lock().await;
            match guard.as_mut() {
                None => true,
                Some(active) => match active.child.try_wait() {
                    Ok(Some(status)) => {
                        tracing::warn!(exit_status = %status, "Python sidecar exited unexpectedly");
                        true
                    }
                    Ok(None) => match active.client.health().await {
                        Ok(health) => {
                            *self.last_health.write().await = Some(health);
                            *self.lifecycle.write().await = SidecarLifecycleState::Running;
                            false
                        }
                        Err(err) => {
                            tracing::warn!(error = %err, "Python sidecar health check failed");
                            true
                        }
                    },
                    Err(err) => {
                        tracing::warn!(error = %err, "Failed checking sidecar process state");
                        true
                    }
                },
            }
        };

        if !needs_restart {
            return Ok(self.status(false).await);
        }

        let backoff = {
            let mut policy = self.restart_policy.lock().await;
            policy.record_and_check(Instant::now())
        };

        let Some(delay) = backoff else {
            self.stop_existing().await;
            *self.lifecycle.write().await = SidecarLifecycleState::Degraded;
            *self.note.write().await =
                "Sidecar stopped after exceeding bounded restart attempts.".to_string();
            return Err(SidecarError::RestartLimitReached);
        };

        tracing::warn!(
            delay_ms = delay.as_millis(),
            "Restarting Python sidecar after bounded backoff"
        );
        tokio::time::sleep(delay).await;
        if *self.shutting_down.read().await {
            return Ok(self.status(false).await);
        }
        self.start_with_config(config).await
    }

    pub async fn reset_restart_policy(&self) {
        self.restart_policy.lock().await.reset();
    }

    async fn stop_existing(&self) {
        let existing = self.active.lock().await.take();
        if let Some(mut active) = existing {
            if let Err(err) = self.platform.terminate_child(&mut active.child) {
                tracing::warn!(pid = active.pid, error = %err, "Error terminating sidecar");
            }
        }
    }

    pub async fn shutdown(&self) {
        *self.shutting_down.write().await = true;
        let _ = self.shutdown_tx.send(true);
        *self.lifecycle.write().await = SidecarLifecycleState::Stopping;
        self.stop_existing().await;
        *self.lifecycle.write().await = SidecarLifecycleState::Stopped;
        *self.last_health.write().await = None;
        *self.note.write().await = "Sidecar shut down cleanly.".to_string();
    }

    pub async fn status(&self, emergency_stop_active: bool) -> RuntimeStatus {
        let port = {
            let guard = self.active.lock().await;
            guard.as_ref().map(|a| a.port).unwrap_or(0)
        };
        let lifecycle = *self.lifecycle.read().await;
        let running = lifecycle == SidecarLifecycleState::Running && port > 0;
        let restart_count = self.restart_policy.lock().await.recent_count();
        let note = self.note.read().await.clone();
        let last_health = self.last_health.read().await.clone();

        RuntimeStatus {
            host_bound: "127.0.0.1",
            port,
            running,
            lifecycle,
            restart_count,
            emergency_stop_active,
            platform: self.platform.platform(),
            arch: std::env::consts::ARCH,
            phase: "phase-5",
            note,
            last_health,
        }
    }
}

pub fn default_sqlite_path(app_data_dir: Option<&Path>) -> PathBuf {
    match app_data_dir {
        Some(dir) => dir.join("ivy.db"),
        None => std::env::temp_dir().join("ivy-dev").join("ivy.db"),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn restart_policy_enforces_bounded_attempts_and_exponential_backoff() {
        let mut policy = RestartPolicy::new(3, Duration::from_secs(60), Duration::from_millis(100));
        let t0 = Instant::now();
        assert_eq!(
            policy.record_and_check(t0),
            Some(Duration::from_millis(100))
        );
        assert_eq!(
            policy.record_and_check(t0 + Duration::from_secs(1)),
            Some(Duration::from_millis(200))
        );
        assert_eq!(
            policy.record_and_check(t0 + Duration::from_secs(2)),
            Some(Duration::from_millis(400))
        );
        // 4th restart within 60s window must be refused (no infinite restarts).
        assert_eq!(policy.record_and_check(t0 + Duration::from_secs(3)), None);

        // Once old attempts expire outside window, restarts are permitted again.
        assert_eq!(
            policy.record_and_check(t0 + Duration::from_secs(65)),
            Some(Duration::from_millis(100))
        );
    }
}
