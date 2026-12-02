use std::collections::HashMap;
use std::time::Duration;

use futures_util::StreamExt;
use reqwest::StatusCode;
use serde::{Deserialize, Serialize};
use serde_json::Value;
use thiserror::Error;
use tokio::sync::watch;
use tokio_tungstenite::tungstenite::client::IntoClientRequest;
use tokio_tungstenite::tungstenite::http::header::{HeaderValue, AUTHORIZATION};
use tokio_tungstenite::tungstenite::Message;

#[derive(Debug, Error)]
pub enum RuntimeClientError {
    #[error("Runtime is not running")]
    NotRunning,
    #[error("HTTP request failed: {0}")]
    Http(String),
    #[error("Runtime returned error ({status}): {message}")]
    ApiError { status: u16, message: String },
    #[error("Invalid response payload: {0}")]
    InvalidPayload(String),
    #[error("WebSocket error: {0}")]
    WebSocket(String),
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct RuntimeHealthDto {
    pub schema_version: String,
    pub status: String,
    pub service: String,
    pub version: String,
    pub python_version: String,
    pub host_bound: String,
    pub port: u16,
    pub uptime_ms: u64,
    pub emergency_stop_active: bool,
    pub checked_at: String,
}

#[derive(Debug, Clone)]
pub struct RuntimeHttpClient {
    http: reqwest::Client,
    base_url: String,
    port: u16,
    token: String,
}

impl RuntimeHttpClient {
    pub fn new(port: u16, token: String) -> Result<Self, RuntimeClientError> {
        let http = reqwest::Client::builder()
            .connect_timeout(Duration::from_secs(2))
            .timeout(Duration::from_secs(15))
            .build()
            .map_err(|e| RuntimeClientError::Http(e.to_string()))?;

        Ok(Self {
            http,
            base_url: format!("http://127.0.0.1:{port}"),
            port,
            token,
        })
    }

    pub fn port(&self) -> u16 {
        self.port
    }

    pub fn ws_task_events_url(&self, task_id: &str) -> String {
        format!("ws://127.0.0.1:{}/v1/tasks/{task_id}/events", self.port)
    }

    pub fn ws_voice_events_url(&self) -> String {
        format!("ws://127.0.0.1:{}/v1/voice/events", self.port)
    }

    pub fn ws_voice_audio_url(&self) -> String {
        format!("ws://127.0.0.1:{}/v1/voice/audio", self.port)
    }

    pub fn token(&self) -> &str {
        &self.token
    }

    async fn decode_response(&self, resp: reqwest::Response) -> Result<Value, RuntimeClientError> {
        let status = resp.status();
        let text = resp
            .text()
            .await
            .map_err(|e| RuntimeClientError::Http(e.to_string()))?;

        if !status.is_success() {
            let msg = serde_json::from_str::<Value>(&text)
                .ok()
                .and_then(|v| {
                    v.get("message")
                        .and_then(|m| m.as_str())
                        .map(str::to_string)
                })
                .unwrap_or_else(|| text.clone());
            return Err(RuntimeClientError::ApiError {
                status: status.as_u16(),
                message: msg,
            });
        }

        serde_json::from_str::<Value>(&text)
            .map_err(|e| RuntimeClientError::InvalidPayload(e.to_string()))
    }

    pub async fn health(&self) -> Result<RuntimeHealthDto, RuntimeClientError> {
        let resp = self
            .http
            .get(format!("{}/v1/health", self.base_url))
            .bearer_auth(&self.token)
            .send()
            .await
            .map_err(|e| RuntimeClientError::Http(e.to_string()))?;
        let val = self.decode_response(resp).await?;
        serde_json::from_value(val).map_err(|e| RuntimeClientError::InvalidPayload(e.to_string()))
    }

    pub async fn capabilities(&self) -> Result<Value, RuntimeClientError> {
        let resp = self
            .http
            .get(format!("{}/v1/capabilities", self.base_url))
            .bearer_auth(&self.token)
            .send()
            .await
            .map_err(|e| RuntimeClientError::Http(e.to_string()))?;
        self.decode_response(resp).await
    }

    pub async fn create_task(
        &self,
        payload: &Value,
        require_approval: bool,
    ) -> Result<Value, RuntimeClientError> {
        let url = if require_approval {
            format!("{}/v1/tasks?require_approval=true", self.base_url)
        } else {
            format!("{}/v1/tasks", self.base_url)
        };
        let resp = self
            .http
            .post(url)
            .bearer_auth(&self.token)
            .json(payload)
            .send()
            .await
            .map_err(|e| RuntimeClientError::Http(e.to_string()))?;
        self.decode_response(resp).await
    }

    pub async fn list_tasks(&self) -> Result<Value, RuntimeClientError> {
        let resp = self
            .http
            .get(format!("{}/v1/tasks", self.base_url))
            .bearer_auth(&self.token)
            .send()
            .await
            .map_err(|e| RuntimeClientError::Http(e.to_string()))?;
        self.decode_response(resp).await
    }

    pub async fn get_task(&self, task_id: &str) -> Result<Value, RuntimeClientError> {
        let resp = self
            .http
            .get(format!("{}/v1/tasks/{task_id}", self.base_url))
            .bearer_auth(&self.token)
            .send()
            .await
            .map_err(|e| RuntimeClientError::Http(e.to_string()))?;
        self.decode_response(resp).await
    }

    pub async fn cancel_task(
        &self,
        task_id: &str,
        reason: &str,
    ) -> Result<Value, RuntimeClientError> {
        let resp = self
            .http
            .post(format!("{}/v1/tasks/{task_id}/cancel", self.base_url))
            .bearer_auth(&self.token)
            .json(&serde_json::json!({ "reason": reason }))
            .send()
            .await
            .map_err(|e| RuntimeClientError::Http(e.to_string()))?;
        self.decode_response(resp).await
    }

    pub async fn submit_approval(
        &self,
        task_id: &str,
        decision: &Value,
    ) -> Result<Value, RuntimeClientError> {
        let resp = self
            .http
            .post(format!("{}/v1/tasks/{task_id}/approval", self.base_url))
            .bearer_auth(&self.token)
            .json(decision)
            .send()
            .await
            .map_err(|e| RuntimeClientError::Http(e.to_string()))?;
        self.decode_response(resp).await
    }

    pub async fn list_tools(&self) -> Result<Value, RuntimeClientError> {
        let resp = self
            .http
            .get(format!("{}/v1/tools", self.base_url))
            .bearer_auth(&self.token)
            .send()
            .await
            .map_err(|e| RuntimeClientError::Http(e.to_string()))?;
        self.decode_response(resp).await
    }

    pub async fn execute_tool(&self, payload: &Value) -> Result<Value, RuntimeClientError> {
        let resp = self
            .http
            .post(format!("{}/v1/tools/execute", self.base_url))
            .bearer_auth(&self.token)
            .json(payload)
            .send()
            .await
            .map_err(|e| RuntimeClientError::Http(e.to_string()))?;
        self.decode_response(resp).await
    }

    pub async fn sync_permissions(&self, snapshot: &Value) -> Result<Value, RuntimeClientError> {
        let resp = self
            .http
            .put(format!("{}/v1/permissions", self.base_url))
            .bearer_auth(&self.token)
            .json(snapshot)
            .send()
            .await
            .map_err(|e| RuntimeClientError::Http(e.to_string()))?;
        self.decode_response(resp).await
    }

    pub async fn sync_providers(
        &self,
        credentials: &HashMap<String, Option<String>>,
    ) -> Result<Value, RuntimeClientError> {
        let resp = self
            .http
            .post(format!("{}/v1/providers/sync", self.base_url))
            .bearer_auth(&self.token)
            .json(&serde_json::json!({ "credentials": credentials }))
            .send()
            .await
            .map_err(|e| RuntimeClientError::Http(e.to_string()))?;
        self.decode_response(resp).await
    }

    pub async fn trigger_emergency_stop(&self, reason: &str) -> Result<Value, RuntimeClientError> {
        let resp = self
            .http
            .post(format!("{}/v1/emergency-stop", self.base_url))
            .bearer_auth(&self.token)
            .json(&serde_json::json!({ "reason": reason }))
            .send()
            .await
            .map_err(|e| RuntimeClientError::Http(e.to_string()))?;
        self.decode_response(resp).await
    }

    pub async fn reset_emergency_stop(&self) -> Result<Value, RuntimeClientError> {
        let resp = self
            .http
            .post(format!("{}/v1/emergency-stop/reset", self.base_url))
            .bearer_auth(&self.token)
            .send()
            .await
            .map_err(|e| RuntimeClientError::Http(e.to_string()))?;
        self.decode_response(resp).await
    }

    pub async fn voice_session(&self) -> Result<Value, RuntimeClientError> {
        let resp = self
            .http
            .get(format!("{}/v1/voice/session", self.base_url))
            .bearer_auth(&self.token)
            .send()
            .await
            .map_err(|e| RuntimeClientError::Http(e.to_string()))?;
        self.decode_response(resp).await
    }

    pub async fn voice_metrics(&self) -> Result<Value, RuntimeClientError> {
        let resp = self
            .http
            .get(format!("{}/v1/voice/metrics", self.base_url))
            .bearer_auth(&self.token)
            .send()
            .await
            .map_err(|e| RuntimeClientError::Http(e.to_string()))?;
        self.decode_response(resp).await
    }

    pub async fn configure_voice(&self, payload: &Value) -> Result<Value, RuntimeClientError> {
        let resp = self
            .http
            .post(format!("{}/v1/voice/configure", self.base_url))
            .bearer_auth(&self.token)
            .json(payload)
            .send()
            .await
            .map_err(|e| RuntimeClientError::Http(e.to_string()))?;
        self.decode_response(resp).await
    }

    pub async fn start_voice(&self, wake_listening: bool) -> Result<Value, RuntimeClientError> {
        let resp = self
            .http
            .post(format!("{}/v1/voice/start", self.base_url))
            .bearer_auth(&self.token)
            .json(&serde_json::json!({ "wake_listening": wake_listening }))
            .send()
            .await
            .map_err(|e| RuntimeClientError::Http(e.to_string()))?;
        self.decode_response(resp).await
    }

    pub async fn stop_voice(&self) -> Result<Value, RuntimeClientError> {
        let resp = self
            .http
            .post(format!("{}/v1/voice/stop", self.base_url))
            .bearer_auth(&self.token)
            .send()
            .await
            .map_err(|e| RuntimeClientError::Http(e.to_string()))?;
        self.decode_response(resp).await
    }

    pub async fn mute_voice(&self, muted: bool) -> Result<Value, RuntimeClientError> {
        let resp = self
            .http
            .post(format!("{}/v1/voice/mute", self.base_url))
            .bearer_auth(&self.token)
            .json(&serde_json::json!({ "muted": muted }))
            .send()
            .await
            .map_err(|e| RuntimeClientError::Http(e.to_string()))?;
        self.decode_response(resp).await
    }

    pub async fn interrupt_voice(&self, reason: &str) -> Result<Value, RuntimeClientError> {
        let resp = self
            .http
            .post(format!("{}/v1/voice/interrupt", self.base_url))
            .bearer_auth(&self.token)
            .json(&serde_json::json!({ "reason": reason }))
            .send()
            .await
            .map_err(|e| RuntimeClientError::Http(e.to_string()))?;
        self.decode_response(resp).await
    }

    pub async fn voice_text_turn(&self, text: &str) -> Result<Value, RuntimeClientError> {
        let resp = self
            .http
            .post(format!("{}/v1/voice/text-turn", self.base_url))
            .bearer_auth(&self.token)
            .json(&serde_json::json!({ "text": text }))
            .send()
            .await
            .map_err(|e| RuntimeClientError::Http(e.to_string()))?;
        self.decode_response(resp).await
    }

    pub async fn clear_voice_transcripts(&self) -> Result<Value, RuntimeClientError> {
        let resp = self
            .http
            .post(format!("{}/v1/voice/transcripts/clear", self.base_url))
            .bearer_auth(&self.token)
            .send()
            .await
            .map_err(|e| RuntimeClientError::Http(e.to_string()))?;
        self.decode_response(resp).await
    }

    pub async fn raw_status_get(
        &self,
        path: &str,
        token_override: Option<&str>,
    ) -> Result<StatusCode, RuntimeClientError> {
        let mut req = self.http.get(format!("{}{path}", self.base_url));
        if let Some(tok) = token_override {
            req = req.bearer_auth(tok);
        }
        let resp = req
            .send()
            .await
            .map_err(|e| RuntimeClientError::Http(e.to_string()))?;
        Ok(resp.status())
    }
}

/// Streams task events from an authenticated WebSocket endpoint with bounded reconnects.
pub async fn stream_task_events<F>(
    ws_url: String,
    token: String,
    mut cancel_rx: watch::Receiver<bool>,
    mut on_event: F,
) -> Result<(), RuntimeClientError>
where
    F: FnMut(Value) + Send,
{
    let mut retries = 0usize;
    const MAX_RETRIES: usize = 3;

    loop {
        if *cancel_rx.borrow() {
            return Ok(());
        }

        let mut request = ws_url
            .as_str()
            .into_client_request()
            .map_err(|e| RuntimeClientError::WebSocket(e.to_string()))?;
        let auth_val = HeaderValue::from_str(&format!("Bearer {token}"))
            .map_err(|e| RuntimeClientError::WebSocket(e.to_string()))?;
        request.headers_mut().insert(AUTHORIZATION, auth_val);

        match tokio_tungstenite::connect_async(request).await {
            Ok((mut ws_stream, _)) => {
                retries = 0;
                loop {
                    tokio::select! {
                        _ = cancel_rx.changed() => {
                            if *cancel_rx.borrow() {
                                let _ = ws_stream.close(None).await;
                                return Ok(());
                            }
                        }
                        msg = ws_stream.next() => {
                            match msg {
                                Some(Ok(Message::Text(txt))) => {
                                    if let Ok(parsed) = serde_json::from_str::<Value>(&txt) {
                                        if parsed.get("type").and_then(|v| v.as_str()) == Some("heartbeat") {
                                            continue;
                                        }
                                        let is_terminal = parsed
                                            .get("payload")
                                            .and_then(|p| p.get("task"))
                                            .and_then(|t| t.get("status"))
                                            .and_then(|s| s.as_str())
                                            .is_some_and(|s| matches!(s, "completed" | "cancelled" | "failed"));
                                        on_event(parsed);
                                        if is_terminal {
                                            let _ = ws_stream.close(None).await;
                                            return Ok(());
                                        }
                                    }
                                }
                                Some(Ok(Message::Close(_))) | None => break,
                                Some(Ok(_)) => {}
                                Some(Err(err)) => {
                                    tracing::warn!(error = %err, "Task WebSocket read error");
                                    break;
                                }
                            }
                        }
                    }
                }
            }
            Err(err) => {
                retries += 1;
                if retries > MAX_RETRIES {
                    return Err(RuntimeClientError::WebSocket(err.to_string()));
                }
                tokio::time::sleep(Duration::from_millis(250 * retries as u64)).await;
                continue;
            }
        }

        retries += 1;
        if retries > MAX_RETRIES {
            return Err(RuntimeClientError::WebSocket(
                "WebSocket disconnected and exceeded reconnect attempts".to_string(),
            ));
        }
        tokio::time::sleep(Duration::from_millis(250 * retries as u64)).await;
    }
}
