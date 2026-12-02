use std::collections::VecDeque;
use std::sync::atomic::{AtomicBool, AtomicU16, AtomicU8, Ordering};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use cpal::traits::{DeviceTrait, HostTrait, StreamTrait};
use cpal::{SampleFormat, StreamConfig};
use futures_util::{SinkExt, StreamExt};
use serde::{Deserialize, Serialize};
use tokio::sync::watch;
use tokio_tungstenite::tungstenite::client::IntoClientRequest;
use tokio_tungstenite::tungstenite::http::header::{HeaderValue, AUTHORIZATION};
use tokio_tungstenite::tungstenite::Message;

fn compute_playback_gain(muted: &AtomicBool, volume: &AtomicU8) -> f32 {
    if muted.load(Ordering::Relaxed) {
        0.0
    } else {
        f32::from(volume.load(Ordering::Relaxed)) / 100.0
    }
}

fn store_playback_rms(target: &AtomicU16, sum_sq: f64, frames: usize) {
    let rms = if frames > 0 {
        (sum_sq / frames as f64).sqrt()
    } else {
        0.0
    };
    let scaled = (rms * 3.2).clamp(0.0, 1.0);
    target.store((scaled * 1000.0) as u16, Ordering::Relaxed);
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct AudioDeviceDto {
    pub device_id: String,
    pub name: String,
    pub kind: &'static str,
    pub is_default: bool,
}

fn sanitize_device_id(raw: &str, fallback_idx: usize, prefix: &str) -> String {
    let cleaned: String = raw
        .chars()
        .map(|c| {
            if c.is_ascii_alphanumeric() || matches!(c, '.' | '_' | ':' | '-') {
                c
            } else {
                '_'
            }
        })
        .take(120)
        .collect();
    if cleaned.is_empty() {
        format!("{prefix}_{fallback_idx}")
    } else {
        cleaned
    }
}

/// Enumerates real system input and output audio devices via `cpal` (CoreAudio/WASAPI).
/// Returns an empty list gracefully on headless machines without audio hardware.
pub fn list_audio_devices() -> Vec<AudioDeviceDto> {
    let host = cpal::default_host();
    let mut devices = Vec::new();

    let default_in_id = host
        .default_input_device()
        .and_then(|d| d.id().ok())
        .map(|id| id.to_string());
    let default_out_id = host
        .default_output_device()
        .and_then(|d| d.id().ok())
        .map(|id| id.to_string());

    if let Ok(inputs) = host.input_devices() {
        for (idx, dev) in inputs.enumerate() {
            let raw_id = dev
                .id()
                .map(|id| id.to_string())
                .unwrap_or_else(|_| format!("in_{idx}"));
            let name = dev
                .description()
                .map(|d| d.name().to_string())
                .unwrap_or_else(|_| format!("Input Device {idx}"));
            let is_default = default_in_id.as_deref() == Some(raw_id.as_str());
            devices.push(AudioDeviceDto {
                device_id: sanitize_device_id(&raw_id, idx, "in"),
                name,
                kind: "input",
                is_default,
            });
        }
    }

    if let Ok(outputs) = host.output_devices() {
        for (idx, dev) in outputs.enumerate() {
            let raw_id = dev
                .id()
                .map(|id| id.to_string())
                .unwrap_or_else(|_| format!("out_{idx}"));
            let name = dev
                .description()
                .map(|d| d.name().to_string())
                .unwrap_or_else(|_| format!("Output Device {idx}"));
            let is_default = default_out_id.as_deref() == Some(raw_id.as_str());
            devices.push(AudioDeviceDto {
                device_id: sanitize_device_id(&raw_id, idx, "out"),
                name,
                kind: "output",
                is_default,
            });
        }
    }

    devices
}

/// Thread-safe audio bridge keeping `!Send` cpal streams isolated on dedicated OS threads
/// while providing instant mute and `<1ms` output buffer flush on interruption.
pub struct AudioPipelineBridge {
    muted: Arc<AtomicBool>,
    volume_pct: Arc<AtomicU8>,
    capturing: Arc<AtomicBool>,
    playback_rms_milli: Arc<AtomicU16>,
    playback_queue: Arc<Mutex<VecDeque<i16>>>,
    ws_stop_tx: tokio::sync::Mutex<Option<watch::Sender<bool>>>,
}

impl Default for AudioPipelineBridge {
    fn default() -> Self {
        Self::new()
    }
}

impl AudioPipelineBridge {
    pub fn new() -> Self {
        Self {
            muted: Arc::new(AtomicBool::new(false)),
            volume_pct: Arc::new(AtomicU8::new(82)),
            capturing: Arc::new(AtomicBool::new(false)),
            playback_rms_milli: Arc::new(AtomicU16::new(0)),
            playback_queue: Arc::new(Mutex::new(VecDeque::with_capacity(32_000))),
            ws_stop_tx: tokio::sync::Mutex::new(None),
        }
    }

    pub fn set_muted(&self, muted: bool) {
        self.muted.store(muted, Ordering::SeqCst);
        if muted {
            self.capturing.store(false, Ordering::SeqCst);
            self.flush_playback();
        }
    }

    pub fn set_volume(&self, volume: u8) {
        self.volume_pct.store(volume.min(100), Ordering::SeqCst);
    }

    pub fn flush_playback(&self) {
        self.playback_rms_milli.store(0, Ordering::Relaxed);
        if let Ok(mut guard) = self.playback_queue.lock() {
            guard.clear();
        }
    }

    pub fn playback_level(&self) -> f32 {
        f32::from(self.playback_rms_milli.load(Ordering::Relaxed)) / 1000.0
    }

    pub fn is_capturing(&self) -> bool {
        self.capturing.load(Ordering::SeqCst)
    }

    pub async fn stop_duplex(&self) {
        self.capturing.store(false, Ordering::SeqCst);
        self.flush_playback();
        if let Some(tx) = self.ws_stop_tx.lock().await.take() {
            let _ = tx.send(true);
        }
    }

    pub async fn start_duplex(
        &self,
        ws_audio_url: String,
        token: String,
        input_device_id: Option<String>,
        output_device_id: Option<String>,
    ) -> Result<(), String> {
        self.stop_duplex().await;
        if self.muted.load(Ordering::SeqCst) {
            return Ok(());
        }

        let (stop_tx, mut stop_rx) = watch::channel(false);
        *self.ws_stop_tx.lock().await = Some(stop_tx);

        let mut request = ws_audio_url
            .as_str()
            .into_client_request()
            .map_err(|e| e.to_string())?;
        let auth_val =
            HeaderValue::from_str(&format!("Bearer {token}")).map_err(|e| e.to_string())?;
        request.headers_mut().insert(AUTHORIZATION, auth_val);

        let (ws_stream, _) = tokio_tungstenite::connect_async(request)
            .await
            .map_err(|e| e.to_string())?;
        let (mut ws_write, mut ws_read) = ws_stream.split();

        let (pcm_tx, mut pcm_rx) = tokio::sync::mpsc::channel::<Vec<u8>>(64);
        let capturing_flag = self.capturing.clone();
        let muted_flag = self.muted.clone();
        capturing_flag.store(true, Ordering::SeqCst);

        // Spawn OS thread for cpal input & output streams (cpal::Stream is !Send on macOS/Windows).
        let playback_buf = self.playback_queue.clone();
        let playback_rms = self.playback_rms_milli.clone();
        let volume_atomic = self.volume_pct.clone();
        let thread_stop = stop_rx.clone();

        std::thread::spawn(move || {
            let host = cpal::default_host();

            let input_dev = input_device_id
                .as_deref()
                .and_then(|target| {
                    host.input_devices().ok()?.find(|d| {
                        d.id()
                            .map(|id| sanitize_device_id(&id.to_string(), 0, "in") == target)
                            .unwrap_or(false)
                    })
                })
                .or_else(|| host.default_input_device());

            let _input_stream = input_dev.and_then(|dev| {
                let cfg = dev.default_input_config().ok()?;
                let sample_rate = cfg.sample_rate();
                let channels = cfg.channels() as usize;
                let stream_cfg: StreamConfig = cfg.into();
                let mut accum: Vec<i16> = Vec::with_capacity(960);
                let step = (sample_rate / 16_000).max(1) as usize;
                let cap_flag = capturing_flag.clone();
                let mut_flag = muted_flag.clone();
                let tx = pcm_tx.clone();

                let stream = match cfg.sample_format() {
                    SampleFormat::F32 => dev
                        .build_input_stream(
                            stream_cfg,
                            move |data: &[f32], _| {
                                if !cap_flag.load(Ordering::Relaxed)
                                    || mut_flag.load(Ordering::Relaxed)
                                {
                                    return;
                                }
                                for frame in data.chunks(channels).step_by(step) {
                                    let mono = frame.iter().sum::<f32>() / channels.max(1) as f32;
                                    let s = (mono.clamp(-1.0, 1.0) * 32767.0) as i16;
                                    accum.push(s);
                                    if accum.len() >= 480 {
                                        let bytes: Vec<u8> =
                                            accum.drain(..).flat_map(|v| v.to_le_bytes()).collect();
                                        let _ = tx.try_send(bytes);
                                    }
                                }
                            },
                            |err| tracing::warn!(error = %err, "Audio input stream error"),
                            None,
                        )
                        .ok()?,
                    SampleFormat::I16 => dev
                        .build_input_stream(
                            stream_cfg,
                            move |data: &[i16], _| {
                                if !cap_flag.load(Ordering::Relaxed)
                                    || mut_flag.load(Ordering::Relaxed)
                                {
                                    return;
                                }
                                for frame in data.chunks(channels).step_by(step) {
                                    let sum: i32 = frame.iter().map(|&x| i32::from(x)).sum();
                                    let mono = (sum / channels.max(1) as i32) as i16;
                                    accum.push(mono);
                                    if accum.len() >= 480 {
                                        let bytes: Vec<u8> =
                                            accum.drain(..).flat_map(|v| v.to_le_bytes()).collect();
                                        let _ = tx.try_send(bytes);
                                    }
                                }
                            },
                            |err| tracing::warn!(error = %err, "Audio input stream error"),
                            None,
                        )
                        .ok()?,
                    _ => return None,
                };
                let _ = stream.play();
                Some(stream)
            });

            let output_dev = output_device_id
                .as_deref()
                .and_then(|target| {
                    host.output_devices().ok()?.find(|d| {
                        d.id()
                            .map(|id| sanitize_device_id(&id.to_string(), 0, "out") == target)
                            .unwrap_or(false)
                    })
                })
                .or_else(|| host.default_output_device());

            let _output_stream = output_dev.and_then(|dev| {
                let cfg = dev.default_output_config().ok()?;
                let channels = cfg.channels() as usize;
                let stream_cfg: StreamConfig = cfg.into();
                let pb_buf = playback_buf.clone();
                let pb_rms = playback_rms.clone();
                let vol_ref = volume_atomic.clone();
                let mut_flag = muted_flag.clone();

                let stream = match cfg.sample_format() {
                    SampleFormat::F32 => {
                        let pb_rms_out = pb_rms.clone();
                        let pb_buf_out = pb_buf.clone();
                        let mut_flag_out = mut_flag.clone();
                        let vol_ref_out = vol_ref.clone();
                        dev.build_output_stream(
                            stream_cfg,
                            move |out: &mut [f32], _| {
                                let gain = compute_playback_gain(&mut_flag_out, &vol_ref_out);
                                let mut guard = match pb_buf_out.lock() {
                                    Ok(g) => g,
                                    Err(_) => {
                                        pb_rms_out.store(0, Ordering::Relaxed);
                                        out.fill(0.0);
                                        return;
                                    }
                                };
                                let mut sum_sq: f64 = 0.0;
                                let mut frames: usize = 0;
                                for frame in out.chunks_mut(channels) {
                                    let sample = guard
                                        .pop_front()
                                        .map(|s| (f32::from(s) / 32768.0) * gain)
                                        .unwrap_or(0.0);
                                    sum_sq += f64::from(sample * sample);
                                    frames += 1;
                                    for ch in frame.iter_mut() {
                                        *ch = sample;
                                    }
                                }
                                store_playback_rms(&pb_rms_out, sum_sq, frames);
                            },
                            |err| tracing::warn!(error = %err, "Audio output stream error"),
                            None,
                        )
                        .ok()?
                    }
                    SampleFormat::I16 => {
                        let pb_rms_out = pb_rms.clone();
                        let pb_buf_out = pb_buf.clone();
                        dev.build_output_stream(
                            stream_cfg,
                            move |out: &mut [i16], _| {
                                let gain = compute_playback_gain(&mut_flag, &vol_ref);
                                let mut guard = match pb_buf_out.lock() {
                                    Ok(g) => g,
                                    Err(_) => {
                                        pb_rms_out.store(0, Ordering::Relaxed);
                                        out.fill(0);
                                        return;
                                    }
                                };
                                let mut sum_sq: f64 = 0.0;
                                let mut frames: usize = 0;
                                for frame in out.chunks_mut(channels) {
                                    let norm = guard
                                        .pop_front()
                                        .map(|s| (f32::from(s) / 32768.0) * gain)
                                        .unwrap_or(0.0);
                                    sum_sq += f64::from(norm * norm);
                                    frames += 1;
                                    let sample = (norm * 32767.0).clamp(-32768.0, 32767.0) as i16;
                                    for ch in frame.iter_mut() {
                                        *ch = sample;
                                    }
                                }
                                store_playback_rms(&pb_rms_out, sum_sq, frames);
                            },
                            |err| tracing::warn!(error = %err, "Audio output stream error"),
                            None,
                        )
                        .ok()?
                    }
                    _ => return None,
                };
                let _ = stream.play();
                Some(stream)
            });

            while !*thread_stop.borrow() {
                std::thread::sleep(Duration::from_millis(50));
                let _ = thread_stop.has_changed();
            }
        });

        let pb_queue = self.playback_queue.clone();
        tokio::spawn(async move {
            loop {
                tokio::select! {
                    _ = stop_rx.changed() => {
                        if *stop_rx.borrow() {
                            let _ = ws_write.close().await;
                            break;
                        }
                    }
                    maybe_pcm = pcm_rx.recv() => {
                        match maybe_pcm {
                            Some(bytes) => {
                                if ws_write.send(Message::Binary(bytes.into())).await.is_err() {
                                    break;
                                }
                            }
                            None => break,
                        }
                    }
                    incoming = ws_read.next() => {
                        match incoming {
                            Some(Ok(Message::Binary(bytes))) => {
                                if let Ok(mut guard) = pb_queue.lock() {
                                    for pair in bytes.chunks_exact(2) {
                                        guard.push_back(i16::from_le_bytes([pair[0], pair[1]]));
                                    }
                                }
                            }
                            Some(Ok(Message::Text(txt))) => {
                                if txt.contains("audio_end") {
                                    if let Ok(mut guard) = pb_queue.lock() {
                                        guard.clear();
                                    }
                                }
                            }
                            Some(Ok(Message::Close(_))) | None => break,
                            _ => {}
                        }
                    }
                }
            }
        });

        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn enumerates_audio_devices_without_panicking_and_flushes_playback_immediately() {
        let devices = list_audio_devices();
        for d in &devices {
            assert!(!d.device_id.is_empty());
            assert!(matches!(d.kind, "input" | "output"));
        }

        let bridge = AudioPipelineBridge::new();
        {
            let mut q = bridge.playback_queue.lock().unwrap();
            q.push_back(1200);
            q.push_back(-1200);
        }
        bridge.flush_playback();
        assert!(bridge.playback_queue.lock().unwrap().is_empty());

        bridge.set_muted(true);
        assert!(!bridge.is_capturing());
    }
}
