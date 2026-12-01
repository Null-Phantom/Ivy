import { useState, type ReactNode } from "react";
import {
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Input,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  StatusBadge,
  Switch,
} from "@ivy/ui";
import type { LocaleCode } from "@ivy/contracts";
import type { IvyThemeMode } from "@ivy/design-tokens";
import { useAppStore } from "../../stores/useAppStore.js";
import { useSettingsStore } from "../../stores/useSettingsStore.js";
import type { AppRoute, SettingsCategory } from "../../types/ui.js";

const SETTINGS_CATEGORIES: Array<{
  id: SettingsCategory;
  label: string;
  integration: "active" | "pending";
}> = [
  { id: "general", label: "General", integration: "active" },
  { id: "appearance", label: "Appearance", integration: "active" },
  { id: "voice", label: "Voice", integration: "pending" },
  { id: "wake-word", label: "Wake word", integration: "pending" },
  { id: "avatar", label: "Avatar", integration: "pending" },
  { id: "language", label: "Language", integration: "active" },
  { id: "privacy", label: "Privacy", integration: "active" },
  { id: "permissions", label: "Permissions", integration: "active" },
  { id: "ai-provider", label: "AI provider", integration: "pending" },
  { id: "automation", label: "Automation", integration: "pending" },
  { id: "notifications", label: "Notifications", integration: "pending" },
  { id: "advanced", label: "Advanced", integration: "active" },
  { id: "about", label: "About Ivy", integration: "active" },
];

interface SettingRowProps {
  title: string;
  description: string;
  badge?: "Local Preference" | "Backend Pending" | "Runtime Readout";
  control: ReactNode;
}

function SettingRow({ title, description, badge, control }: SettingRowProps) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-[var(--ivy-border)] bg-[var(--ivy-surface-elevated)] px-4 py-3.5">
      <div className="min-w-0 flex-1 space-y-0.5">
        <div className="flex flex-wrap items-center gap-2">
          <p className="text-sm font-medium text-[var(--ivy-text-primary)]">{title}</p>
          {badge ? (
            <StatusBadge tone={badge === "Backend Pending" ? "warn" : "neutral"}>
              {badge}
            </StatusBadge>
          ) : null}
        </div>
        <p className="text-xs text-[var(--ivy-text-secondary)]">{description}</p>
      </div>
      <div className="shrink-0">{control}</div>
    </div>
  );
}

export function SettingsScreen() {
  const { settings, activeCategory, setActiveCategory, updateSettings, resetDefaults } =
    useSettingsStore();
  const {
    setRoute,
    pushToast,
    runtime,
    inTauri,
    providerKeys,
    saveKeychainSecret,
    deleteKeychainSecret,
    restartSidecar,
  } = useAppStore();
  const [selectedKeyProvider, setSelectedKeyProvider] = useState("openai");
  const [keyDraft, setKeyDraft] = useState("");

  const currentMeta = SETTINGS_CATEGORIES.find((c) => c.id === activeCategory)!;

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-[var(--ivy-text-primary)]">Settings</h2>
          <p className="text-xs text-[var(--ivy-text-secondary)]">
            Local UI preferences persist immediately. Backend-dependent toggles are labeled clearly
            until Phases 2–4 connect them.
          </p>
        </div>
        <Button
          size="sm"
          variant="outline"
          onClick={() => {
            resetDefaults();
            pushToast({ title: "Settings reset to defaults", tone: "info" });
          }}
        >
          Reset Defaults
        </Button>
      </div>

      <div className="grid gap-5 md:grid-cols-[220px_1fr]">
        <nav
          aria-label="Settings categories"
          className="flex flex-row gap-1 overflow-x-auto pb-1 md:flex-col md:overflow-visible md:pb-0"
        >
          {SETTINGS_CATEGORIES.map((cat) => {
            const active = cat.id === activeCategory;
            return (
              <button
                key={cat.id}
                type="button"
                aria-current={active ? "true" : undefined}
                onClick={() => setActiveCategory(cat.id)}
                className={`flex shrink-0 cursor-pointer items-center justify-between gap-2 rounded-xl px-3 py-2 text-left text-xs font-medium transition-colors ${
                  active
                    ? "bg-[var(--ivy-accent-soft)] text-[var(--ivy-accent)]"
                    : "text-[var(--ivy-text-secondary)] hover:bg-[var(--ivy-surface-subtle)] hover:text-[var(--ivy-text-primary)]"
                }`}
              >
                <span>{cat.label}</span>
                {cat.integration === "pending" ? (
                  <span
                    className="h-1.5 w-1.5 rounded-full bg-[var(--ivy-warning)]"
                    title="Backend integration pending"
                  />
                ) : null}
              </button>
            );
          })}
        </nav>

        <Card>
          <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-2 border-b border-[var(--ivy-border)] pb-4">
            <div>
              <CardTitle className="text-base">{currentMeta.label}</CardTitle>
              <CardDescription>
                {currentMeta.integration === "pending"
                  ? "Preferences save locally; underlying runtime engine is scheduled for upcoming phases."
                  : "Connected to local UI preferences or Tauri runtime host."}
              </CardDescription>
            </div>
            <StatusBadge tone={currentMeta.integration === "pending" ? "warn" : "good"}>
              {currentMeta.integration === "pending" ? "Backend Pending" : "Active"}
            </StatusBadge>
          </CardHeader>

          <CardContent className="space-y-3 pt-4">
            {activeCategory === "general" ? (
              <>
                <SettingRow
                  title="Default opening screen"
                  description="Choose which workspace view opens when Ivy launches."
                  badge="Local Preference"
                  control={
                    <Select
                      value={settings.defaultRoute}
                      onValueChange={(v) => updateSettings({ defaultRoute: v as AppRoute })}
                    >
                      <SelectTrigger className="w-40" aria-label="Default opening screen">
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="assistant">Assistant</SelectItem>
                        <SelectItem value="tasks">Tasks</SelectItem>
                        <SelectItem value="history">History</SelectItem>
                        <SelectItem value="permissions">Permissions</SelectItem>
                      </SelectContent>
                    </Select>
                  }
                />
                <SettingRow
                  title="Launch Ivy at system login"
                  description="Autostart helper registration via Tauri autostart plugin (pending)."
                  badge="Backend Pending"
                  control={
                    <Switch
                      aria-label="Launch Ivy at system login"
                      checked={settings.launchAtLogin}
                      onCheckedChange={(v) => updateSettings({ launchAtLogin: v })}
                    />
                  }
                />
              </>
            ) : null}

            {activeCategory === "appearance" ? (
              <>
                <SettingRow
                  title="Theme"
                  description="Switch between dark-first charcoal, light porcelain, or OS appearance."
                  badge="Local Preference"
                  control={
                    <Select
                      value={settings.theme}
                      onValueChange={(v) => updateSettings({ theme: v as IvyThemeMode })}
                    >
                      <SelectTrigger className="w-36" aria-label="Theme">
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="dark">Dark</SelectItem>
                        <SelectItem value="light">Light</SelectItem>
                        <SelectItem value="system">System</SelectItem>
                      </SelectContent>
                    </Select>
                  }
                />
                <SettingRow
                  title="Reduced motion"
                  description="Minimize avatar and waveform motion across all views."
                  badge="Local Preference"
                  control={
                    <Switch
                      aria-label="Reduced motion"
                      checked={settings.reducedMotion}
                      onCheckedChange={(v) => updateSettings({ reducedMotion: v })}
                    />
                  }
                />
                <SettingRow
                  title="Compact spacing"
                  description="Slightly tighten padding for smaller desktop displays."
                  badge="Local Preference"
                  control={
                    <Switch
                      aria-label="Compact spacing"
                      checked={settings.compactDensity}
                      onCheckedChange={(v) => updateSettings({ compactDensity: v })}
                    />
                  }
                />
              </>
            ) : null}

            {activeCategory === "voice" ? (
              <>
                <SettingRow
                  title="Voice persona"
                  description="Default natural female voice with male voice alternative (Phase 2 TTS/Realtime)."
                  badge="Backend Pending"
                  control={
                    <Select
                      value={settings.voiceGender}
                      onValueChange={(v) => updateSettings({ voiceGender: v as "female" | "male" })}
                    >
                      <SelectTrigger className="w-40" aria-label="Voice persona">
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="female">Female (Default)</SelectItem>
                        <SelectItem value="male">Male</SelectItem>
                      </SelectContent>
                    </Select>
                  }
                />
                <SettingRow
                  title="Allow voice interruptions (barge-in)"
                  description="Stop Ivy speaking immediately when you start speaking."
                  badge="Backend Pending"
                  control={
                    <Switch
                      aria-label="Allow voice interruptions"
                      checked={settings.bargeInEnabled}
                      onCheckedChange={(v) => updateSettings({ bargeInEnabled: v })}
                    />
                  }
                />
              </>
            ) : null}

            {activeCategory === "wake-word" ? (
              <>
                <SettingRow
                  title="Enable local wake word"
                  description="Listen locally on-device for the wake phrase without cloud streaming."
                  badge="Backend Pending"
                  control={
                    <Switch
                      aria-label="Enable local wake word"
                      checked={settings.wakeWordEnabled}
                      onCheckedChange={(v) => updateSettings({ wakeWordEnabled: v })}
                    />
                  }
                />
                <SettingRow
                  title="Wake phrase"
                  description="Custom phrase displayed in the idle presence indicator."
                  badge="Backend Pending"
                  control={
                    <Input
                      className="w-44"
                      aria-label="Wake phrase"
                      value={settings.wakeWordPhrase}
                      onChange={(e) => updateSettings({ wakeWordPhrase: e.target.value })}
                    />
                  }
                />
              </>
            ) : null}

            {activeCategory === "avatar" ? (
              <>
                <SettingRow
                  title="3D render quality"
                  description="Controls future React Three Fiber character shader & shadow fidelity."
                  badge="Backend Pending"
                  control={
                    <Select
                      value={settings.avatarQuality}
                      onValueChange={(v) =>
                        updateSettings({ avatarQuality: v as "balanced" | "high" })
                      }
                    >
                      <SelectTrigger className="w-36" aria-label="3D render quality">
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="balanced">Balanced</SelectItem>
                        <SelectItem value="high">High</SelectItem>
                      </SelectContent>
                    </Select>
                  }
                />
                <SettingRow
                  title="Calm idle breathing"
                  description="Subtle ambient animation in the avatar container while waiting."
                  badge="Local Preference"
                  control={
                    <Switch
                      aria-label="Calm idle breathing"
                      checked={settings.avatarIdleBreathing}
                      onCheckedChange={(v) => updateSettings({ avatarIdleBreathing: v })}
                    />
                  }
                />
                <SettingRow
                  title="Eye gaze tracking"
                  description="Subtle cursor/attention tracking for the Phase 3 3D human avatar."
                  badge="Backend Pending"
                  control={
                    <Switch
                      aria-label="Eye gaze tracking"
                      checked={settings.avatarGazeTracking}
                      onCheckedChange={(v) => updateSettings({ avatarGazeTracking: v })}
                    />
                  }
                />
              </>
            ) : null}

            {activeCategory === "language" ? (
              <SettingRow
                title="Primary conversation language"
                description="Supports natural switching across English, Hindi, and Hinglish."
                badge="Local Preference"
                control={
                  <Select
                    value={settings.locale}
                    onValueChange={(v) => updateSettings({ locale: v as LocaleCode })}
                  >
                    <SelectTrigger className="w-48" aria-label="Primary conversation language">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value="en-IN">English (India · en-IN)</SelectItem>
                      <SelectItem value="en-US">English (US · en-US)</SelectItem>
                      <SelectItem value="hi-IN">Hindi (Devanagari · hi-IN)</SelectItem>
                      <SelectItem value="hi-Latn">Hinglish (hi-Latn)</SelectItem>
                    </SelectContent>
                  </Select>
                }
              />
            ) : null}

            {activeCategory === "privacy" ? (
              <>
                <SettingRow
                  title="Persist debug microphone recordings"
                  description="Disabled by default. Raw audio remains transient in memory only."
                  badge="Backend Pending"
                  control={
                    <Switch
                      aria-label="Persist debug microphone recordings"
                      checked={settings.storeAudioDebug}
                      onCheckedChange={(v) => updateSettings({ storeAudioDebug: v })}
                    />
                  }
                />
                <SettingRow
                  title="Persist observation screenshots"
                  description="Disabled by default. Screen captures are discarded after verification."
                  badge="Backend Pending"
                  control={
                    <Switch
                      aria-label="Persist observation screenshots"
                      checked={settings.storeScreenshots}
                      onCheckedChange={(v) => updateSettings({ storeScreenshots: v })}
                    />
                  }
                />
                <SettingRow
                  title="Error telemetry (privacy-filtered)"
                  description="Opt-in crash reporting with PII/secret scrubbing before upload."
                  badge="Backend Pending"
                  control={
                    <Switch
                      aria-label="Error telemetry"
                      checked={settings.telemetryOptIn}
                      onCheckedChange={(v) => updateSettings({ telemetryOptIn: v })}
                    />
                  }
                />
              </>
            ) : null}

            {activeCategory === "permissions" ? (
              <SettingRow
                title="OS & runtime capability controls"
                description="Inspect actual OS permission status for Microphone, Screen Observation, Accessibility, Automation, and Notifications."
                badge="Runtime Readout"
                control={
                  <Button size="sm" onClick={() => setRoute("permissions")}>
                    Open Permissions Center
                  </Button>
                }
              />
            ) : null}

            {activeCategory === "ai-provider" ? (
              <>
                <SettingRow
                  title="Voice & reasoning transport"
                  description="Select between OpenAI Realtime evaluation and decoupled STT/LLM/TTS providers."
                  badge="Backend Pending"
                  control={
                    <Select
                      value={settings.preferredVoiceProvider}
                      onValueChange={(v) =>
                        updateSettings({
                          preferredVoiceProvider: v as "openai_realtime" | "decoupled_stt_tts",
                        })
                      }
                    >
                      <SelectTrigger className="w-52" aria-label="Voice transport">
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="openai_realtime">OpenAI Realtime (Eval)</SelectItem>
                        <SelectItem value="decoupled_stt_tts">Decoupled STT + TTS</SelectItem>
                      </SelectContent>
                    </Select>
                  }
                />

                <div className="space-y-3 rounded-xl border border-[var(--ivy-border)] bg-[var(--ivy-surface-elevated)] p-4">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <p className="text-sm font-medium text-[var(--ivy-text-primary)]">
                        OS Keychain Credentials
                      </p>
                      <p className="text-xs text-[var(--ivy-text-secondary)]">
                        Stored in macOS Keychain or Windows Credential Manager via Rust — never
                        saved in frontend code or browser storage.
                      </p>
                    </div>
                    <StatusBadge tone={inTauri ? "good" : "neutral"}>
                      {inTauri ? "Keychain Connected" : "Desktop Required"}
                    </StatusBadge>
                  </div>

                  {providerKeys.length > 0 ? (
                    <div className="grid gap-2 sm:grid-cols-3">
                      {providerKeys.map((pk) => (
                        <div
                          key={pk.provider}
                          className="flex items-center justify-between gap-2 rounded-lg border border-[var(--ivy-border)] bg-[var(--ivy-surface)] px-3 py-2 text-xs"
                        >
                          <span className="font-medium capitalize text-[var(--ivy-text-primary)]">
                            {pk.provider}
                          </span>
                          <div className="flex items-center gap-1.5">
                            <StatusBadge tone={pk.configured ? "good" : "neutral"}>
                              {pk.configured ? "Stored" : "Unset"}
                            </StatusBadge>
                            {pk.configured ? (
                              <Button
                                size="sm"
                                variant="ghost"
                                onClick={() => void deleteKeychainSecret(pk.provider)}
                              >
                                Clear
                              </Button>
                            ) : null}
                          </div>
                        </div>
                      ))}
                    </div>
                  ) : null}

                  <div className="flex flex-wrap items-center gap-2">
                    <Select value={selectedKeyProvider} onValueChange={setSelectedKeyProvider}>
                      <SelectTrigger className="w-36" aria-label="Credential provider">
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="openai">OpenAI</SelectItem>
                        <SelectItem value="elevenlabs">ElevenLabs</SelectItem>
                        <SelectItem value="deepgram">Deepgram</SelectItem>
                      </SelectContent>
                    </Select>
                    <Input
                      type="password"
                      value={keyDraft}
                      onChange={(e) => setKeyDraft(e.target.value)}
                      placeholder="Paste API key to store in OS Keychain..."
                      aria-label="Provider API key"
                      disabled={!inTauri}
                      className="min-w-[200px] flex-1"
                    />
                    <Button
                      size="sm"
                      disabled={!inTauri || !keyDraft.trim()}
                      onClick={() => {
                        const secret = keyDraft;
                        setKeyDraft("");
                        void saveKeychainSecret(selectedKeyProvider, secret);
                      }}
                    >
                      Save to Keychain
                    </Button>
                  </div>
                </div>
              </>
            ) : null}

            {activeCategory === "automation" ? (
              <>
                <SettingRow
                  title="Confirm before sensitive external actions"
                  description="Always request explicit approval before sending messages, submitting forms, or modifying external accounts."
                  badge="Backend Pending"
                  control={
                    <Switch
                      aria-label="Confirm before sensitive external actions"
                      checked={settings.requireConfirmExternal}
                      onCheckedChange={(v) => updateSettings({ requireConfirmExternal: v })}
                    />
                  }
                />
                <SettingRow
                  title="Isolated Playwright browser profile"
                  description="Run browser automation in an isolated workspace profile."
                  badge="Backend Pending"
                  control={
                    <Switch
                      aria-label="Isolated Playwright browser profile"
                      checked={settings.browserIsolation}
                      onCheckedChange={(v) => updateSettings({ browserIsolation: v })}
                    />
                  }
                />
              </>
            ) : null}

            {activeCategory === "notifications" ? (
              <>
                <SettingRow
                  title="Desktop task notifications"
                  description="Notify when background tasks complete or require approval."
                  badge="Backend Pending"
                  control={
                    <Switch
                      aria-label="Desktop task notifications"
                      checked={settings.desktopNotifications}
                      onCheckedChange={(v) => updateSettings({ desktopNotifications: v })}
                    />
                  }
                />
                <SettingRow
                  title="Subtle audio cues"
                  description="Play gentle start/stop tones when voice capture toggles."
                  badge="Backend Pending"
                  control={
                    <Switch
                      aria-label="Subtle audio cues"
                      checked={settings.soundCues}
                      onCheckedChange={(v) => updateSettings({ soundCues: v })}
                    />
                  }
                />
              </>
            ) : null}

            {activeCategory === "advanced" ? (
              <>
                <SettingRow
                  title="Show UI preview state switcher"
                  description="Display Idle / Listening / Thinking / Speaking preview buttons on the Assistant screen."
                  badge="Local Preference"
                  control={
                    <Switch
                      aria-label="Show UI preview state switcher"
                      checked={settings.showStatePreviewControls}
                      onCheckedChange={(v) => updateSettings({ showStatePreviewControls: v })}
                    />
                  }
                />
                <SettingRow
                  title="Localhost IPC & Sidecar Supervisor"
                  description={
                    inTauri && runtime
                      ? `Bound to ${runtime.host_bound}:${runtime.port} (${runtime.platform}/${runtime.arch}) · Lifecycle: ${runtime.lifecycle} · Restarts: ${runtime.restart_count}`
                      : "Desktop runtime binds strictly to 127.0.0.1 with per-launch bearer auth when launched via Tauri."
                  }
                  badge="Runtime Readout"
                  control={
                    <div className="flex items-center gap-2">
                      <StatusBadge tone={inTauri && runtime?.running ? "good" : "neutral"}>
                        {inTauri && runtime ? `${runtime.host_bound}:${runtime.port}` : "127.0.0.1"}
                      </StatusBadge>
                      {inTauri ? (
                        <Button size="sm" variant="outline" onClick={() => void restartSidecar()}>
                          Restart Sidecar
                        </Button>
                      ) : null}
                    </div>
                  }
                />
              </>
            ) : null}

            {activeCategory === "about" ? (
              <div className="space-y-3 text-xs leading-relaxed text-[var(--ivy-text-secondary)]">
                <p className="text-sm font-semibold text-[var(--ivy-text-primary)]">
                  Ivy Desktop · v0.1.0 (Phase 1 UI &amp; Design System)
                </p>
                <p>
                  Built with React, TypeScript, Tailwind CSS, Radix/shadcn primitives, Framer
                  Motion, Tauri 2, Rust, and Python 3.12+.
                </p>
                <div className="rounded-xl border border-[var(--ivy-border)] bg-[var(--ivy-surface-elevated)] p-3.5">
                  <p className="font-semibold text-[var(--ivy-text-primary)]">
                    Unfinished Integrations (Upcoming Phases)
                  </p>
                  <ul className="mt-1.5 list-disc space-y-1 pl-4">
                    <li>
                      Phase 2: Live microphone capture, local wake-word, STT/TTS &amp; Realtime
                      audio
                    </li>
                    <li>
                      Phase 3: Rigged 3D human character &amp; audio-synced viseme blendshapes
                    </li>
                    <li>
                      Phase 4: LangGraph planner/verifier, Playwright, Windows UIA &amp; macOS AX
                    </li>
                    <li>
                      Phase 5: Signed/notarized installers, telemetry scrubbing &amp; soak tests
                    </li>
                  </ul>
                </div>
              </div>
            ) : null}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
