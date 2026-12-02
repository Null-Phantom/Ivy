import { motion } from "framer-motion";
import { AlertTriangle, Eye, EyeOff, Loader2, Maximize2, Minimize2, Sparkles } from "lucide-react";
import {
  Component,
  lazy,
  Suspense,
  useCallback,
  useMemo,
  useState,
  type ErrorInfo,
  type ReactNode,
} from "react";
import { IconButton, StatusBadge } from "@ivy/ui";
import type { VoiceGender } from "@ivy/contracts";
import {
  AVATAR_ASSETS,
  AVATAR_SIZE_CLASSES,
  supportsWebGL,
} from "../features/avatar/avatarConfig.js";
import type { ActiveLipSyncTimeline } from "../features/avatar/visemeMapper.js";
import type {
  AssistantActivityState,
  AvatarExpressionState,
  AvatarQualityPreset,
  AvatarRenderMetrics,
  AvatarSizePreset,
} from "../types/ui.js";
import { Waveform } from "./Waveform.js";

const LazyDigitalHumanStage = lazy(() => import("../features/avatar/DigitalHumanStage.js"));

export interface AvatarContainerProps {
  state: AssistantActivityState;
  expression: AvatarExpressionState;
  gender: VoiceGender;
  quality: AvatarQualityPreset;
  size: AvatarSizePreset;
  visible: boolean;
  muted: boolean;
  reducedMotion: boolean;
  idleBreathing: boolean;
  gazeTracking: boolean;
  wakeWordEnabled: boolean;
  wakeWordPhrase: string;
  lipSyncTimeline: ActiveLipSyncTimeline | null;
  hardwarePlaybackRms: number;
  forceFallback?: boolean;
  onToggleVisibility?: () => void;
  onCycleSize?: () => void;
  onMetrics?: (metrics: AvatarRenderMetrics) => void;
}

const EXPRESSION_LABEL: Record<AvatarExpressionState, string> = {
  idle: "Ready",
  listening: "Listening",
  thinking: "Thinking",
  speaking: "Speaking",
  interrupted: "Interrupted",
  completed: "Completed",
};

interface ErrorBoundaryState {
  hasError: boolean;
  errorMessage: string | null;
}

class AvatarErrorBoundary extends Component<
  { children: ReactNode; onErrorReset?: () => void; fallback: (err: string | null) => ReactNode },
  ErrorBoundaryState
> {
  state: ErrorBoundaryState = { hasError: false, errorMessage: null };

  static getDerivedStateFromError(error: Error): ErrorBoundaryState {
    return { hasError: true, errorMessage: error.message || "3D rendering failed." };
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    void error;
    void info;
  }

  render() {
    if (this.state.hasError) {
      return this.props.fallback(this.state.errorMessage);
    }
    return this.props.children;
  }
}

function AvatarFallbackPortrait({
  expression,
  muted,
  reducedMotion,
  idleBreathing,
  reason,
}: {
  expression: AvatarExpressionState;
  muted: boolean;
  reducedMotion: boolean;
  idleBreathing: boolean;
  reason?: string | null;
}) {
  const isAnimated = !reducedMotion && (expression !== "idle" || idleBreathing);
  return (
    <div
      className="flex h-full w-full flex-col items-center justify-center gap-2 rounded-2xl border border-[var(--ivy-border)] bg-[radial-gradient(circle_at_50%_35%,var(--ivy-halo),var(--ivy-surface-subtle)_78%)] p-4 text-center"
      data-testid="avatar-fallback-portrait"
    >
      <motion.div
        className="flex h-20 w-20 items-center justify-center rounded-full border border-[var(--ivy-border-strong)] bg-[var(--ivy-surface-elevated)] shadow-[var(--ivy-shadow-soft)]"
        animate={
          isAnimated && expression === "speaking" && !muted
            ? { scale: [1, 1.05, 0.99, 1.04, 1] }
            : isAnimated
              ? { scale: [1, 1.02, 1] }
              : undefined
        }
        transition={{ duration: expression === "speaking" ? 1.0 : 4.0, repeat: Infinity }}
      >
        <Sparkles className="h-7 w-7 text-[var(--ivy-accent)]" aria-hidden="true" />
      </motion.div>
      <span className="text-xs font-medium text-[var(--ivy-text-primary)]">
        Ivy Companion Presence
      </span>
      {reason ? (
        <span className="max-w-[240px] text-[11px] text-[var(--ivy-text-secondary)]">{reason}</span>
      ) : null}
    </div>
  );
}

export function AvatarContainer({
  state,
  expression,
  gender,
  quality,
  size,
  visible,
  muted,
  reducedMotion,
  idleBreathing,
  gazeTracking,
  wakeWordEnabled,
  wakeWordPhrase,
  lipSyncTimeline,
  hardwarePlaybackRms,
  forceFallback = false,
  onToggleVisibility,
  onCycleSize,
  onMetrics,
}: AvatarContainerProps) {
  const webglReady = useMemo(() => (forceFallback ? false : supportsWebGL()), [forceFallback]);
  const [loadedKey, setLoadedKey] = useState<string | null>(null);
  const [retrySeed, setRetrySeed] = useState(0);
  const activeKey = `${gender}-${retrySeed}`;
  const modelLoaded = loadedKey === activeKey;

  const handleReady = useCallback(() => {
    setLoadedKey(activeKey);
  }, [activeKey]);

  const badgeTone =
    expression === "listening"
      ? "good"
      : expression === "interrupted"
        ? "warn"
        : expression === "speaking" || expression === "thinking" || expression === "completed"
          ? "active"
          : "neutral";

  const dotColor =
    expression === "listening"
      ? "bg-emerald-400"
      : expression === "interrupted"
        ? "bg-amber-400"
        : expression === "speaking" || expression === "thinking" || expression === "completed"
          ? "bg-[var(--ivy-accent)]"
          : "bg-[var(--ivy-text-muted)]";

  const sizeClass = AVATAR_SIZE_CLASSES[size];
  const assetMeta = AVATAR_ASSETS[gender];

  return (
    <div
      className="relative flex flex-col justify-between rounded-3xl border border-[var(--ivy-border)] bg-[var(--ivy-surface)] p-4 shadow-[var(--ivy-shadow-soft)]"
      aria-label={`Ivy avatar presence (${EXPRESSION_LABEL[expression]})`}
    >
      {/* Top Bar: Expression status + Compact Size/Visibility Controls */}
      <div className="mb-2.5 flex items-center justify-between gap-2 text-xs">
        <StatusBadge tone={badgeTone}>
          <span className={`h-1.5 w-1.5 rounded-full ${dotColor}`} />
          {EXPRESSION_LABEL[expression]}
        </StatusBadge>

        <div className="flex items-center gap-1">
          {onCycleSize ? (
            <IconButton
              label={`Resize avatar (${size})`}
              tooltip={`Avatar size: ${size}`}
              variant="ghost"
              size="sm"
              onClick={onCycleSize}
              icon={
                size === "expanded" ? (
                  <Minimize2 className="h-3.5 w-3.5" />
                ) : (
                  <Maximize2 className="h-3.5 w-3.5" />
                )
              }
            />
          ) : null}
          {onToggleVisibility ? (
            <IconButton
              label={visible ? "Hide 3D avatar" : "Show 3D avatar"}
              tooltip={visible ? "Hide avatar" : "Show avatar"}
              variant="ghost"
              size="sm"
              onClick={onToggleVisibility}
              icon={visible ? <EyeOff className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
            />
          ) : null}
        </div>
      </div>

      {/* Main 3D Stage (or compact hidden / fallback view) */}
      {!visible ? (
        <div
          className="flex h-28 flex-col items-center justify-center rounded-2xl border border-dashed border-[var(--ivy-border)] bg-[var(--ivy-surface-subtle)] px-4 text-center"
          data-testid="avatar-hidden-state"
        >
          <p className="text-xs font-medium text-[var(--ivy-text-primary)]">3D Avatar Hidden</p>
          <p className="mt-1 text-[11px] text-[var(--ivy-text-secondary)]">
            GPU rendering paused. Show avatar anytime to restore visual presence.
          </p>
        </div>
      ) : (
        <div
          className={`relative w-full overflow-hidden rounded-2xl border border-[var(--ivy-border)] bg-[radial-gradient(ellipse_at_50%_20%,var(--ivy-halo),var(--ivy-surface-subtle)_82%)] ${sizeClass}`}
        >
          {webglReady ? (
            <AvatarErrorBoundary
              key={`${gender}-${retrySeed}`}
              fallback={(errMsg) => (
                <div className="flex h-full flex-col items-center justify-center gap-2 p-3">
                  <AvatarFallbackPortrait
                    expression={expression}
                    muted={muted}
                    reducedMotion={reducedMotion}
                    idleBreathing={idleBreathing}
                    reason={errMsg ?? "WebGL 3D avatar unavailable on this graphics driver."}
                  />
                  <button
                    type="button"
                    onClick={() => {
                      setLoadedKey(null);
                      setRetrySeed((s) => s + 1);
                    }}
                    className="inline-flex cursor-pointer items-center gap-1 rounded-lg border border-[var(--ivy-border)] bg-[var(--ivy-surface)] px-2.5 py-1 text-[11px] text-[var(--ivy-text-primary)] hover:border-[var(--ivy-accent-border)]"
                  >
                    <AlertTriangle className="h-3 w-3 text-amber-400" aria-hidden="true" />
                    Retry 3D Avatar
                  </button>
                </div>
              )}
            >
              {!modelLoaded ? (
                <div
                  className="pointer-events-none absolute inset-0 z-10 flex flex-col items-center justify-center gap-2 bg-[var(--ivy-surface-subtle)]/80"
                  role="status"
                >
                  <Loader2 className="h-5 w-5 animate-spin text-[var(--ivy-accent)]" />
                  <span className="text-[11px] text-[var(--ivy-text-secondary)]">
                    Loading 3D digital human ({assetMeta.gender})...
                  </span>
                </div>
              ) : null}
              <Suspense fallback={null}>
                <LazyDigitalHumanStage
                  key={`${gender}-${retrySeed}`}
                  gender={gender}
                  expression={expression}
                  quality={quality}
                  reducedMotion={reducedMotion}
                  idleBreathing={idleBreathing}
                  gazeTracking={gazeTracking}
                  muted={muted}
                  lipSyncTimeline={lipSyncTimeline}
                  hardwarePlaybackRms={hardwarePlaybackRms}
                  onReady={handleReady}
                  onMetrics={onMetrics}
                />
              </Suspense>
            </AvatarErrorBoundary>
          ) : (
            <AvatarFallbackPortrait
              expression={expression}
              muted={muted}
              reducedMotion={reducedMotion}
              idleBreathing={idleBreathing}
              reason="3D WebGL viewport unavailable in this environment · fallback active"
            />
          )}
        </div>
      )}

      {/* Subtle Voice Activity Waveform + Live Presence Caption */}
      <div className="mt-3 space-y-1.5">
        <Waveform state={state} muted={muted} reducedMotion={reducedMotion} />
        <p className="text-center text-xs text-[var(--ivy-text-secondary)]">
          {expression === "interrupted"
            ? "Speech interrupted · transitioning to listening"
            : expression === "completed"
              ? "Response completed"
              : state === "speaking"
                ? muted
                  ? "Lip-sync paused · audio output muted"
                  : "Lip-sync synchronized with voice output"
                : state === "listening"
                  ? "Attentive listening · stop or speak anytime"
                  : state === "thinking"
                    ? "Planning & verifying next steps"
                    : wakeWordEnabled
                      ? `Wake word armed: "${wakeWordPhrase}"`
                      : `${assetMeta.label} · ${quality} quality`}
        </p>
      </div>
    </div>
  );
}
