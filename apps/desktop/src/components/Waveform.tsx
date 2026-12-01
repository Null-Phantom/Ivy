import { motion } from "framer-motion";
import type { AssistantActivityState } from "../types/ui.js";

const BAR_FACTORS = [0.35, 0.65, 0.92, 0.55, 1.0, 0.72, 0.88, 0.48, 0.78, 0.6, 0.42];

export interface WaveformProps {
  state: AssistantActivityState;
  muted?: boolean;
  reducedMotion?: boolean;
  className?: string;
}

export function Waveform({
  state,
  muted = false,
  reducedMotion = false,
  className,
}: WaveformProps) {
  const active = (state === "listening" || state === "speaking") && !muted;
  const thinking = state === "thinking";

  return (
    <div
      role="img"
      aria-label={
        muted
          ? "Audio muted"
          : active
            ? `Voice waveform active (${state})`
            : thinking
              ? "Assistant thinking cadence"
              : "Voice waveform idle"
      }
      className={`flex h-8 items-center justify-center gap-1 ${className ?? ""}`.trim()}
    >
      {BAR_FACTORS.map((factor, index) => {
        const baseHeight = active ? Math.round(6 + factor * 20) : thinking ? 8 : 4;
        const peakHeight = active ? Math.round(10 + factor * 22) : thinking ? 14 : 4;
        const barColor =
          state === "listening"
            ? "bg-emerald-400"
            : state === "speaking" && !muted
              ? "bg-[var(--ivy-accent)]"
              : thinking
                ? "bg-[var(--ivy-accent-border)]"
                : "bg-[var(--ivy-border-strong)]";

        if (reducedMotion || (!active && !thinking)) {
          return (
            <span
              key={index}
              className={`w-1 rounded-full transition-all duration-200 ${barColor}`}
              style={{ height: `${baseHeight}px` }}
            />
          );
        }

        return (
          <motion.span
            key={index}
            className={`w-1 rounded-full ${barColor}`}
            animate={{
              height: [
                baseHeight,
                peakHeight,
                Math.max(4, Math.round(baseHeight * 0.65)),
                baseHeight,
              ],
              opacity: active ? [0.7, 1, 0.8, 0.7] : [0.45, 0.85, 0.45],
            }}
            transition={{
              duration: active ? 0.9 + (index % 3) * 0.18 : 1.6,
              repeat: Infinity,
              delay: index * 0.06,
              ease: "easeInOut",
            }}
          />
        );
      })}
    </div>
  );
}
