import type { ApprovalRequest, LocaleCode, Task, VoiceGender } from "@ivy/contracts";
import type { IvyThemeMode } from "@ivy/design-tokens";

export type AppRoute = "assistant" | "tasks" | "history" | "permissions" | "settings";

export type AssistantActivityState = "idle" | "listening" | "thinking" | "speaking";

export type AvatarExpressionState =
  "idle" | "listening" | "thinking" | "speaking" | "interrupted" | "completed";

export type AvatarQualityPreset = "low" | "balanced" | "high";

export type AvatarSizePreset = "compact" | "standard" | "expanded";

export interface AvatarRenderMetrics {
  fps: number;
  geometries: number;
  textures: number;
  triangles: number;
  jsHeapMb: number | null;
  quality: AvatarQualityPreset;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant" | "system";
  content: string;
  timestamp: string;
  locale?: LocaleCode;
  linkedTaskId?: string;
  isPreview?: boolean;
}

export interface ConversationThread {
  id: string;
  title: string;
  preview: string;
  locale: LocaleCode;
  updatedAt: string;
  messages: ChatMessage[];
}

export interface TaskWorkspaceItem {
  task: Task;
  pendingApproval: ApprovalRequest | null;
  recoverySuggestion: string | null;
  completionEvidence: string | null;
  isPreview: boolean;
}

export type SettingsCategory =
  | "general"
  | "appearance"
  | "voice"
  | "wake-word"
  | "avatar"
  | "language"
  | "privacy"
  | "permissions"
  | "ai-provider"
  | "automation"
  | "notifications"
  | "advanced"
  | "about";

export interface IvySettingsState {
  // Persisted local UI preferences
  theme: IvyThemeMode;
  reducedMotion: boolean;
  compactDensity: boolean;
  launchAtLogin: boolean;
  defaultRoute: AppRoute;
  locale: LocaleCode;

  // Voice & Wake Word
  voiceGender: VoiceGender;
  outputVolume: number;
  bargeInEnabled: boolean;
  inputDeviceId: string | null;
  outputDeviceId: string | null;
  wakeWordEnabled: boolean;
  wakeWordPhrase: string;
  wakeWordSensitivity: number;

  // 3D Digital Human Avatar
  avatarVisible: boolean;
  avatarSize: AvatarSizePreset;
  avatarQuality: AvatarQualityPreset;
  avatarIdleBreathing: boolean;
  avatarGazeTracking: boolean;

  // Privacy & Notifications
  retainTranscripts: boolean;
  storeAudioDebug: boolean;
  storeScreenshots: boolean;
  telemetryOptIn: boolean;
  desktopNotifications: boolean;
  soundCues: boolean;

  // AI Provider & Automation (awaiting Phase 1/2/4 runtime wiring)
  preferredVoiceProvider: "openai_realtime" | "decoupled_stt_tts";
  requireConfirmExternal: boolean;
  browserIsolation: boolean;
  showStatePreviewControls: boolean;
}
