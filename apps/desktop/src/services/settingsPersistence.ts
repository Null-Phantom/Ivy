import { z } from "zod";
import { LocaleCodeSchema, VoiceGenderSchema } from "@ivy/contracts";
import type { IvySettingsState } from "../types/ui.js";

const STORAGE_KEY = "ivy.desktop.settings.v1";

export const DEFAULT_SETTINGS: IvySettingsState = {
  theme: "dark",
  reducedMotion: false,
  compactDensity: false,
  launchAtLogin: false,
  defaultRoute: "assistant",
  locale: "en-IN",

  voiceGender: "female",
  outputVolume: 82,
  bargeInEnabled: true,
  inputDeviceId: null,
  outputDeviceId: null,
  wakeWordEnabled: false,
  wakeWordPhrase: "Hey Ivy",
  wakeWordSensitivity: 60,

  avatarVisible: true,
  avatarSize: "standard",
  avatarQuality: "balanced",
  avatarIdleBreathing: true,
  avatarGazeTracking: true,

  retainTranscripts: false,
  storeAudioDebug: false,
  storeScreenshots: false,
  telemetryOptIn: false,
  desktopNotifications: true,
  soundCues: true,

  preferredVoiceProvider: "openai_realtime",
  requireConfirmExternal: true,
  browserIsolation: true,
  showStatePreviewControls: true,
};

const SettingsSchema = z.object({
  theme: z.enum(["dark", "light", "system"]),
  reducedMotion: z.boolean(),
  compactDensity: z.boolean(),
  launchAtLogin: z.boolean(),
  defaultRoute: z.enum(["assistant", "tasks", "history", "permissions", "settings"]),
  locale: LocaleCodeSchema,
  voiceGender: VoiceGenderSchema,
  outputVolume: z.number().int().min(0).max(100),
  bargeInEnabled: z.boolean(),
  inputDeviceId: z.string().nullable().optional().default(null),
  outputDeviceId: z.string().nullable().optional().default(null),
  wakeWordEnabled: z.boolean(),
  wakeWordPhrase: z.string().min(1).max(64),
  wakeWordSensitivity: z.number().int().min(10).max(100),
  avatarVisible: z.boolean().optional().default(true),
  avatarSize: z.enum(["compact", "standard", "expanded"]).optional().default("standard"),
  avatarQuality: z.enum(["low", "balanced", "high"]),
  avatarIdleBreathing: z.boolean(),
  avatarGazeTracking: z.boolean(),
  retainTranscripts: z.boolean().optional().default(false),
  storeAudioDebug: z.boolean(),
  storeScreenshots: z.boolean(),
  telemetryOptIn: z.boolean(),
  desktopNotifications: z.boolean(),
  soundCues: z.boolean(),
  preferredVoiceProvider: z.enum(["openai_realtime", "decoupled_stt_tts"]),
  requireConfirmExternal: z.boolean(),
  browserIsolation: z.boolean(),
  showStatePreviewControls: z.boolean(),
});

export function loadPersistedSettings(): IvySettingsState {
  if (typeof window === "undefined") {
    return DEFAULT_SETTINGS;
  }
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return DEFAULT_SETTINGS;
    const parsed = SettingsSchema.safeParse(JSON.parse(raw));
    return parsed.success ? parsed.data : DEFAULT_SETTINGS;
  } catch {
    return DEFAULT_SETTINGS;
  }
}

export function savePersistedSettings(settings: IvySettingsState): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(settings));
  } catch {
    // Storage quota or restricted environment; fail gracefully without crashing UI.
  }
}
