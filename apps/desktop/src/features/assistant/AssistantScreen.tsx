import { ArrowUp, Loader2, Mic, MicOff, Square, Volume2, VolumeX } from "lucide-react";
import { useState, type KeyboardEvent } from "react";
import { Button, IconButton, StatusBadge, Textarea } from "@ivy/ui";
import { AvatarContainer } from "../../components/AvatarContainer.js";
import { Waveform } from "../../components/Waveform.js";
import { useAppStore } from "../../stores/useAppStore.js";
import { useAssistantStore } from "../../stores/useAssistantStore.js";
import { useSettingsStore } from "../../stores/useSettingsStore.js";
import type { AssistantActivityState } from "../../types/ui.js";

const SUGGESTIONS = [
  "Aaj ka schedule aur pending tasks check karo",
  "Summarize my active project status",
  "Open Permissions Center and check mic readiness",
] as const;

const STATE_OPTIONS: Array<{ id: AssistantActivityState; label: string }> = [
  { id: "idle", label: "Idle" },
  { id: "listening", label: "Listening" },
  { id: "thinking", label: "Thinking" },
  { id: "speaking", label: "Speaking" },
];

export function AssistantScreen() {
  const [draft, setDraft] = useState("");
  const setRoute = useAppStore((s) => s.setRoute);
  const pushToast = useAppStore((s) => s.pushToast);
  const inTauri = useAppStore((s) => s.inTauri);
  const runtime = useAppStore((s) => s.runtime);

  const {
    activityState,
    avatarExpression,
    activeLipSync,
    hardwarePlaybackRms,
    voiceSession,
    voiceMetrics,
    liveTranscript,
    thinkingStage,
    volume,
    muted,
    conversations,
    activeConversationId,
    setActivityState,
    setAvatarMetrics,
    setVolume,
    toggleMute,
    toggleMicCapture,
    interruptSpeech,
    submitPrompt,
    selectTask,
  } = useAssistantStore();

  const { settings, updateSettings } = useSettingsStore();
  const activeThread = conversations.find((c) => c.id === activeConversationId) ?? null;
  const runtimeConnected = Boolean(inTauri && runtime?.running);

  const handleCycleAvatarSize = () => {
    const order = ["compact", "standard", "expanded"] as const;
    const idx = order.indexOf(settings.avatarSize);
    const nextSize = order[(idx + 1) % order.length] ?? "standard";
    updateSettings({ avatarSize: nextSize });
  };

  const handleMicToggle = () => {
    if (runtimeConnected) {
      void toggleMicCapture(settings.inputDeviceId, settings.outputDeviceId).catch(
        (err: unknown) => {
          pushToast({
            title: "Voice Capture Unavailable",
            description:
              err instanceof Error ? err.message : "Could not toggle microphone capture.",
            tone: "error",
          });
        },
      );
      return;
    }
    setActivityState(activityState === "listening" ? "idle" : "listening");
  };

  const handleInterrupt = () => {
    void interruptSpeech().catch((err: unknown) => {
      pushToast({
        title: "Interruption Notice",
        description: err instanceof Error ? err.message : "Could not interrupt speech playback.",
        tone: "error",
      });
    });
  };

  const handleSend = () => {
    if (!draft.trim()) return;
    const prompt = draft;
    const connected = runtimeConnected;
    setDraft("");
    void submitPrompt(prompt, settings.locale, connected)
      .then(() => {
        if (!connected) {
          pushToast({
            title: "Queued in UI Preview",
            description: "Live AI runtime & voice responses connect when sidecar is running.",
            tone: "info",
          });
        }
      })
      .catch((err: unknown) => {
        pushToast({
          title: "Task Creation Failed",
          description: err instanceof Error ? err.message : "Could not reach runtime sidecar.",
          tone: "error",
        });
      });
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      handleSend();
    }
  };

  return (
    <div className="flex h-full flex-col gap-5">
      {/* Top Companion & Voice Activity Stage */}
      <div
        className={`grid gap-5 ${
          settings.avatarSize === "expanded"
            ? "lg:grid-cols-[360px_1fr]"
            : "lg:grid-cols-[310px_1fr]"
        }`}
      >
        <AvatarContainer
          state={activityState}
          expression={avatarExpression}
          gender={settings.voiceGender}
          quality={settings.avatarQuality}
          size={settings.avatarSize}
          visible={settings.avatarVisible}
          muted={muted}
          reducedMotion={settings.reducedMotion}
          idleBreathing={settings.avatarIdleBreathing}
          gazeTracking={settings.avatarGazeTracking}
          wakeWordEnabled={settings.wakeWordEnabled}
          wakeWordPhrase={settings.wakeWordPhrase}
          lipSyncTimeline={activeLipSync}
          hardwarePlaybackRms={hardwarePlaybackRms}
          onToggleVisibility={() => updateSettings({ avatarVisible: !settings.avatarVisible })}
          onCycleSize={handleCycleAvatarSize}
          onMetrics={setAvatarMetrics}
        />

        {/* Contextual Activity Surface + State-specific Controls */}
        <section
          aria-label="Voice and activity controls"
          className="flex flex-col justify-between rounded-3xl border border-[var(--ivy-border)] bg-[var(--ivy-surface)] p-5 shadow-[var(--ivy-shadow-soft)]"
        >
          <div className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <StatusBadge tone="neutral">{settings.locale}</StatusBadge>
                <StatusBadge tone="neutral">
                  Voice: {settings.voiceGender === "female" ? "Female (Default)" : "Male"}
                </StatusBadge>
                {voiceSession?.state === "wake_listening" ? (
                  <StatusBadge tone="active">
                    Wake Word Active ({voiceSession.wake_word_engine})
                  </StatusBadge>
                ) : null}
                {muted ? <StatusBadge tone="warn">Muted</StatusBadge> : null}
              </div>
              {settings.showStatePreviewControls ? (
                <div
                  role="group"
                  aria-label="Preview assistant states"
                  className="flex flex-wrap items-center gap-1 rounded-xl border border-[var(--ivy-border)] bg-[var(--ivy-surface-subtle)] p-1"
                >
                  {STATE_OPTIONS.map((opt) => (
                    <button
                      key={opt.id}
                      type="button"
                      onClick={() => setActivityState(opt.id)}
                      className={`cursor-pointer rounded-lg px-2.5 py-1 text-[11px] font-medium transition-colors ${
                        activityState === opt.id
                          ? "bg-[var(--ivy-surface)] text-[var(--ivy-text-primary)] shadow-xs"
                          : "text-[var(--ivy-text-secondary)] hover:text-[var(--ivy-text-primary)]"
                      }`}
                    >
                      {opt.label}
                    </button>
                  ))}
                </div>
              ) : null}
            </div>

            {activityState === "idle" ? (
              <div className="py-2">
                <h2 className="text-xl font-semibold tracking-tight text-[var(--ivy-text-primary)]">
                  Good evening. How can I help you today?
                </h2>
                <p className="mt-1.5 text-sm text-[var(--ivy-text-secondary)]">
                  Ask in Hindi, Hinglish, or English. Voice capture and wake-word detection remain
                  off until you enable them.
                </p>
                {voiceSession?.state === "wake_listening" ? (
                  <p className="mt-2 text-xs text-emerald-400">
                    Local wake-word engine ({voiceSession.wake_word_engine}) listening on-device —
                    zero idle audio streamed to cloud providers.
                  </p>
                ) : null}
                {voiceSession?.error_message ? (
                  <p
                    role="alert"
                    className="mt-2 rounded-xl border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-xs text-amber-300"
                  >
                    {voiceSession.error_message}
                  </p>
                ) : null}
              </div>
            ) : null}

            {activityState === "listening" ? (
              <div className="space-y-3 rounded-2xl border border-emerald-500/30 bg-emerald-500/5 p-4">
                <div className="flex items-center justify-between gap-3">
                  <div className="flex items-center gap-2 text-sm font-medium text-emerald-400">
                    <Mic className="h-4 w-4" aria-hidden="true" />
                    <span>Listening · Microphone Live</span>
                  </div>
                  <Button size="sm" variant="outline" onClick={handleMicToggle}>
                    <Square className="h-3.5 w-3.5" aria-hidden="true" />
                    Cancel / Stop
                  </Button>
                </div>
                <Waveform state="listening" reducedMotion={settings.reducedMotion} />
                <p className="rounded-xl bg-[var(--ivy-surface)] px-3 py-2 text-sm text-[var(--ivy-text-primary)]">
                  {liveTranscript || "Listening for speech..."}
                </p>
              </div>
            ) : null}

            {activityState === "thinking" ? (
              <div className="space-y-2.5 rounded-2xl border border-[var(--ivy-accent-border)] bg-[var(--ivy-accent-soft)] p-4">
                <div className="flex items-center justify-between gap-3">
                  <div className="flex items-center gap-2.5 text-sm font-medium text-[var(--ivy-accent)]">
                    <Loader2
                      className={`h-4 w-4 ${settings.reducedMotion ? "" : "animate-spin"}`}
                      aria-hidden="true"
                    />
                    <span>Thinking</span>
                  </div>
                  <Button size="sm" variant="ghost" onClick={handleInterrupt}>
                    Cancel
                  </Button>
                </div>
                <p className="text-sm text-[var(--ivy-text-primary)]">{thinkingStage}</p>
                <p className="text-xs text-[var(--ivy-text-secondary)]">
                  Checking permissions and verification criteria before acting.
                </p>
              </div>
            ) : null}

            {activityState === "speaking" ? (
              <div className="space-y-3 rounded-2xl border border-[var(--ivy-accent-border)] bg-[var(--ivy-surface-elevated)] p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2 text-sm font-medium text-[var(--ivy-accent)]">
                    <span>Speaking · Avatar lip-sync active</span>
                  </div>
                  <Button size="sm" variant="danger" onClick={handleInterrupt}>
                    <Square className="h-3.5 w-3.5" aria-hidden="true" />
                    Interrupt
                  </Button>
                </div>

                <Waveform state="speaking" muted={muted} reducedMotion={settings.reducedMotion} />

                <div className="flex items-center gap-3 pt-1">
                  <IconButton
                    label={muted ? "Unmute Ivy voice" : "Mute Ivy voice"}
                    tooltip={muted ? "Unmute" : "Mute"}
                    icon={muted ? <VolumeX className="h-4 w-4" /> : <Volume2 className="h-4 w-4" />}
                    onClick={toggleMute}
                  />
                  <label className="flex flex-1 items-center gap-2 text-xs text-[var(--ivy-text-secondary)]">
                    <span className="sr-only">Voice output volume</span>
                    <input
                      type="range"
                      min={0}
                      max={100}
                      value={muted ? 0 : volume}
                      onChange={(e) => setVolume(Number(e.target.value))}
                      className="h-1.5 w-full cursor-pointer accent-[var(--ivy-accent)]"
                      aria-label="Voice output volume"
                    />
                    <span className="w-8 text-right tabular-nums">
                      {muted ? "0%" : `${volume}%`}
                    </span>
                  </label>
                </div>
              </div>
            ) : null}
          </div>

          <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-[var(--ivy-border)] pt-3 text-xs text-[var(--ivy-text-muted)]">
            {voiceMetrics &&
            (voiceMetrics.stt_latency_ms !== null ||
              voiceMetrics.time_to_first_audio_ms !== null ||
              voiceMetrics.interruption_latency_ms !== null) ? (
              <span className="tabular-nums">
                Latency — STT:{" "}
                {voiceMetrics.stt_latency_ms !== null
                  ? `${Math.round(voiceMetrics.stt_latency_ms)} ms`
                  : "—"}{" "}
                · First Audio:{" "}
                {voiceMetrics.time_to_first_audio_ms !== null
                  ? `${Math.round(voiceMetrics.time_to_first_audio_ms)} ms`
                  : "—"}
                {voiceMetrics.interruption_latency_ms !== null
                  ? ` · Interrupt: ${voiceMetrics.interruption_latency_ms.toFixed(1)} ms`
                  : ""}
              </span>
            ) : (
              <span>
                Quick access: review active plans in Tasks or manage consent in Permissions.
              </span>
            )}
            <div className="flex items-center gap-2">
              <Button size="sm" variant="ghost" onClick={() => setRoute("tasks")}>
                View Tasks
              </Button>
              <Button size="sm" variant="ghost" onClick={() => setRoute("history")}>
                History
              </Button>
            </div>
          </div>
        </section>
      </div>

      {/* Conversation Stream */}
      <section
        aria-label="Conversation"
        className="flex min-h-[220px] flex-1 flex-col justify-between rounded-3xl border border-[var(--ivy-border)] bg-[var(--ivy-surface)] p-5 shadow-[var(--ivy-shadow-soft)]"
      >
        <div className="space-y-4 overflow-y-auto pr-1">
          {!activeThread || activeThread.messages.length === 0 ? (
            <div className="flex flex-col items-center justify-center py-8 text-center">
              <p className="text-sm font-medium text-[var(--ivy-text-primary)]">
                Start a conversation with Ivy
              </p>
              <p className="mt-1 text-xs text-[var(--ivy-text-secondary)]">
                Try a prompt below to inspect the conversation flow (UI preview mode).
              </p>
              <div className="mt-4 flex flex-wrap justify-center gap-2">
                {SUGGESTIONS.map((prompt) => (
                  <button
                    key={prompt}
                    type="button"
                    onClick={() => setDraft(prompt)}
                    className="cursor-pointer rounded-full border border-[var(--ivy-border)] bg-[var(--ivy-surface-elevated)] px-3.5 py-1.5 text-xs text-[var(--ivy-text-secondary)] transition-colors hover:border-[var(--ivy-accent-border)] hover:text-[var(--ivy-text-primary)]"
                  >
                    {prompt}
                  </button>
                ))}
              </div>
            </div>
          ) : (
            activeThread.messages.map((msg) => {
              const isUser = msg.role === "user";
              return (
                <div
                  key={msg.id}
                  className={`flex flex-col ${isUser ? "items-end" : "items-start"}`}
                >
                  <div
                    className={`max-w-[82%] rounded-2xl px-4 py-3 text-sm leading-relaxed ${
                      isUser
                        ? "bg-[var(--ivy-accent)] text-[var(--ivy-accent-fg)]"
                        : "border border-[var(--ivy-border)] bg-[var(--ivy-surface-elevated)] text-[var(--ivy-text-primary)]"
                    }`}
                  >
                    <p>{msg.content}</p>
                    {msg.linkedTaskId ? (
                      <button
                        type="button"
                        onClick={() => {
                          selectTask(msg.linkedTaskId!);
                          setRoute("tasks");
                        }}
                        className="mt-2 inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-[var(--ivy-accent-border)] bg-[var(--ivy-accent-soft)] px-2.5 py-1 text-xs font-medium text-[var(--ivy-accent)] hover:opacity-90"
                      >
                        Inspect linked task steps
                      </button>
                    ) : null}
                  </div>
                  <span className="mt-1 px-1 text-[11px] text-[var(--ivy-text-muted)]">
                    {isUser ? "You" : "Ivy"} ·{" "}
                    {new Date(msg.timestamp).toLocaleTimeString([], {
                      hour: "2-digit",
                      minute: "2-digit",
                    })}
                  </span>
                </div>
              );
            })
          )}
        </div>

        {/* Bottom Composer */}
        <div className="mt-4 flex items-end gap-2.5 border-t border-[var(--ivy-border)] pt-4">
          <IconButton
            label={activityState === "listening" ? "Stop voice input" : "Start voice input"}
            tooltip={activityState === "listening" ? "Stop listening" : "Toggle voice capture"}
            variant={activityState === "listening" ? "primary" : "secondary"}
            onClick={handleMicToggle}
            icon={<Mic className="h-4 w-4" />}
          />

          <IconButton
            label={muted ? "Unmute microphone and voice" : "Mute microphone and voice"}
            tooltip={muted ? "Unmute" : "Mute"}
            variant={muted ? "danger" : "secondary"}
            onClick={toggleMute}
            icon={muted ? <MicOff className="h-4 w-4" /> : <Volume2 className="h-4 w-4" />}
          />

          <Textarea
            rows={1}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={handleKeyDown}
            placeholder="Message Ivy in English, Hindi, or Hinglish..."
            aria-label="Message Ivy"
            className="min-h-[40px] max-h-32 flex-1 py-2"
          />

          <Button
            type="button"
            disabled={!draft.trim()}
            onClick={handleSend}
            aria-label="Send message"
          >
            <ArrowUp className="h-4 w-4" aria-hidden="true" />
            <span>Send</span>
          </Button>
        </div>
      </section>
    </div>
  );
}
