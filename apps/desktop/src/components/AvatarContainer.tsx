import { motion } from "framer-motion";
import { Sparkles } from "lucide-react";
import { StatusBadge } from "@ivy/ui";
import type { AssistantActivityState } from "../types/ui.js";
import { Waveform } from "./Waveform.js";

export interface AvatarContainerProps {
  state: AssistantActivityState;
  muted: boolean;
  reducedMotion: boolean;
  idleBreathing: boolean;
  wakeWordEnabled: boolean;
  wakeWordPhrase: string;
}

const STATE_LABEL: Record<AssistantActivityState, string> = {
  idle: "Ready",
  listening: "Listening",
  thinking: "Thinking",
  speaking: "Speaking",
};

export function AvatarContainer({
  state,
  muted,
  reducedMotion,
  idleBreathing,
  wakeWordEnabled,
  wakeWordPhrase,
}: AvatarContainerProps) {
  const isAnimated = !reducedMotion && (state !== "idle" || idleBreathing);

  const ringColor =
    state === "listening"
      ? "border-emerald-400/50"
      : state === "speaking"
        ? "border-[var(--ivy-accent-border)]"
        : state === "thinking"
          ? "border-[var(--ivy-accent)]/40"
          : "border-[var(--ivy-border-strong)]";

  return (
    <div
      className="relative flex flex-col items-center justify-center rounded-3xl border border-[var(--ivy-border)] bg-[var(--ivy-surface)] px-6 py-7 shadow-[var(--ivy-shadow-soft)]"
      aria-label={`Ivy avatar presence (${STATE_LABEL[state]})`}
    >
      <div className="mb-3 flex w-full items-center justify-between text-xs">
        <StatusBadge
          tone={
            state === "listening"
              ? "good"
              : state === "speaking" || state === "thinking"
                ? "active"
                : "neutral"
          }
        >
          <span
            className={`h-1.5 w-1.5 rounded-full ${
              state === "listening"
                ? "bg-emerald-400"
                : state === "speaking" || state === "thinking"
                  ? "bg-[var(--ivy-accent)]"
                  : "bg-[var(--ivy-text-muted)]"
            }`}
          />
          {STATE_LABEL[state]}
        </StatusBadge>
        <span className="rounded-full border border-[var(--ivy-border)] px-2.5 py-0.5 text-[11px] text-[var(--ivy-text-muted)]">
          3D Rig · Phase 3
        </span>
      </div>

      {/* Calm sculpted presence orb ready to host the Three.js / R3F character rig in Phase 3 */}
      <div className="relative my-2 flex h-36 w-36 items-center justify-center">
        <motion.div
          className={`absolute inset-0 rounded-full border ${ringColor}`}
          style={{
            background: "radial-gradient(circle at 50% 45%, var(--ivy-halo), transparent 72%)",
          }}
          animate={
            isAnimated
              ? {
                  scale: state === "idle" ? [1, 1.03, 1] : [1, 1.08, 1],
                  opacity: state === "idle" ? [0.65, 0.9, 0.65] : [0.8, 1, 0.8],
                }
              : undefined
          }
          transition={{
            duration: state === "idle" ? 4.2 : 1.8,
            repeat: Infinity,
            ease: "easeInOut",
          }}
        />
        <motion.div
          className="relative flex h-24 w-24 flex-col items-center justify-center rounded-full border border-[var(--ivy-border-strong)] bg-[var(--ivy-surface-elevated)] shadow-[var(--ivy-shadow-elevated)]"
          animate={
            isAnimated && state === "thinking"
              ? { rotate: [0, 3, -3, 0] }
              : isAnimated && state === "speaking" && !muted
                ? { scale: [1, 1.04, 0.99, 1.03, 1] }
                : undefined
          }
          transition={{
            duration: state === "speaking" ? 1.1 : 2.4,
            repeat: Infinity,
            ease: "easeInOut",
          }}
        >
          <Sparkles className="h-6 w-6 text-[var(--ivy-accent)]" aria-hidden="true" />
          <span className="mt-1 text-[11px] font-medium tracking-wide text-[var(--ivy-text-secondary)]">
            IVY
          </span>
        </motion.div>
      </div>

      <Waveform state={state} muted={muted} reducedMotion={reducedMotion} className="mt-1" />

      <p className="mt-2.5 text-center text-xs text-[var(--ivy-text-secondary)]">
        {state === "speaking"
          ? muted
            ? "Lip-sync active · audio output muted"
            : "Avatar lip-sync cadence active (Phase 1 preview)"
          : state === "listening"
            ? "Microphone active · ready for cancellation anytime"
            : state === "thinking"
              ? "Planning & verifying next steps"
              : wakeWordEnabled
                ? `Wake word armed: "${wakeWordPhrase}" (engine pending Phase 2)`
                : "Wake word off · type or activate voice to begin"}
      </p>
    </div>
  );
}
