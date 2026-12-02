import type { VisemeId } from "@ivy/contracts";
import type { AvatarExpressionState } from "../../types/ui.js";

export interface TimedVisemeCue {
  startMs: number;
  endMs: number;
  viseme: VisemeId;
  intensity: number;
}

export interface ActiveLipSyncTimeline {
  turnId: string;
  startedAtPerfMs: number;
  accumulatedMs: number;
  rmsLevel: number;
  isFinal: boolean;
  cues: TimedVisemeCue[];
}

/**
 * Exact morph target mappings grounded in the VALID GLB facial blendshape dictionary
 * (`H_DDS_HighRes` face mesh + `h_TeethDown` lower jaw/teeth mesh).
 */
export const VISEME_TO_HEAD_MORPHS: Record<VisemeId, Record<string, number>> = {
  sil: {},
  aa: { "h_expressions.AE_AA_h": 0.85, "h_expressions.MouthOpen_h": 0.34 },
  ao: { "h_expressions.AO_a_h": 0.84, "h_expressions.MouthOpen_h": 0.24 },
  e: { "h_expressions.Ax_E_h": 0.8, "h_expressions.MouthOpen_h": 0.14 },
  ih: { "h_expressions.TD_I_h": 0.78 },
  oh: { "h_expressions.UH_OO_h": 0.84, "h_expressions.AO_a_h": 0.24 },
  uw: { "h_expressions.UW_U_h": 0.88, "h_expressions.Kiss_h": 0.22 },
  fv: { "h_expressions.FV_h": 0.85 },
  s: { "h_expressions.S_h": 0.8 },
  sh: { "h_expressions.SH_CH_h": 0.8 },
  mbp: { "h_expressions.MPB_Up_h": 0.76, "h_expressions.MPB_Down_h": 0.76 },
  kg: { "h_expressions.KG_h": 0.74 },
  th: { "h_expressions.H_EST_h": 0.78 },
};

export const VISEME_TO_TEETH_MORPHS: Record<VisemeId, Record<string, number>> = {
  sil: {},
  aa: { "h_teeth.t_AE_AA_h": 0.85, "h_teeth.t_MouthOpen_h": 0.34 },
  ao: { "h_teeth.t_AO_a_h": 0.84, "h_teeth.t_MouthOpen_h": 0.24 },
  e: { "h_teeth.t_Ax_E_h": 0.8, "h_teeth.t_MouthOpen_h": 0.14 },
  ih: { "h_teeth.t_TD_I_h": 0.78 },
  oh: { "h_teeth.t_UH_OO_h": 0.84, "h_teeth.t_AO_a_h": 0.24 },
  uw: { "h_teeth.t_UW_U_h": 0.88 },
  fv: { "h_teeth.t_FV_h": 0.85 },
  s: { "h_teeth.t_S_h": 0.8 },
  sh: { "h_teeth.t_SH_CH_h": 0.8 },
  mbp: { "h_teeth.t_MPB_h": 0.76 },
  kg: { "h_teeth.t_KG_h": 0.74 },
  th: { "h_teeth.t_H_EST_h": 0.78 },
};

export interface SampledLipSync {
  active: boolean;
  viseme: VisemeId;
  energy: number;
  headMorphs: Record<string, number>;
  teethMorphs: Record<string, number>;
}

/**
 * Sample deterministic audio-aligned viseme weights at `nowPerfMs`.
 * Returns empty weights immediately when interrupted, muted, or not speaking.
 */
export function sampleLipSyncState(params: {
  timeline: ActiveLipSyncTimeline | null;
  nowPerfMs: number;
  hardwareRms: number;
  expression: AvatarExpressionState;
  muted: boolean;
}): SampledLipSync {
  const { timeline, nowPerfMs, hardwareRms, expression, muted } = params;
  if (muted || expression !== "speaking" || !timeline || timeline.cues.length === 0) {
    return { active: false, viseme: "sil", energy: 0, headMorphs: {}, teethMorphs: {} };
  }

  const elapsedMs = Math.max(0, nowPerfMs - timeline.startedAtPerfMs);
  const lastCue = timeline.cues[timeline.cues.length - 1]!;

  if (timeline.isFinal && elapsedMs > lastCue.endMs && hardwareRms <= 0.02) {
    return { active: false, viseme: "sil", energy: 0, headMorphs: {}, teethMorphs: {} };
  }

  // Locate cue matching real elapsed audio clock; if hardware stream slightly outlives final cue,
  // wrap cleanly over existing spoken phonemes rather than generating random motion.
  let cue = timeline.cues.find((c) => elapsedMs >= c.startMs && elapsedMs <= c.endMs);
  if (!cue) {
    if (hardwareRms > 0.02 && lastCue.endMs > 0) {
      const wrappedMs = elapsedMs % lastCue.endMs;
      cue = timeline.cues.find((c) => wrappedMs >= c.startMs && wrappedMs <= c.endMs) ?? lastCue;
    } else {
      cue = lastCue;
    }
  }

  const effectiveEnergy =
    cue.viseme === "sil"
      ? 0
      : Math.max(hardwareRms > 0.02 ? hardwareRms : cue.intensity, 0) * (cue.intensity || 0.7);
  const clampedEnergy = Math.max(0, Math.min(1, effectiveEnergy));

  // Smoothly envelope edges within each cue slice so transitions aren't robotic steps.
  const cueSpan = Math.max(1, cue.endMs - cue.startMs);
  const localProgress = Math.max(0, Math.min(1, (elapsedMs - cue.startMs) / cueSpan));
  const envelope = Math.sin(Math.PI * Math.max(0.15, Math.min(0.85, localProgress)));
  const gain = clampedEnergy * envelope;

  const headMorphs: Record<string, number> = {};
  const teethMorphs: Record<string, number> = {};
  for (const [k, w] of Object.entries(VISEME_TO_HEAD_MORPHS[cue.viseme])) {
    headMorphs[k] = w * gain;
  }
  for (const [k, w] of Object.entries(VISEME_TO_TEETH_MORPHS[cue.viseme])) {
    teethMorphs[k] = w * gain;
  }

  return {
    active: gain > 0.01,
    viseme: cue.viseme,
    energy: clampedEnergy,
    headMorphs,
    teethMorphs,
  };
}

export interface AvatarFramePose {
  eyeBlink: number;
  smileClose: number;
  smileOpen: number;
  browUp: number;
  browDown: number;
  squint: number;
  headRotX: number;
  headRotY: number;
  headRotZ: number;
  neckRotX: number;
  spineBreathY: number;
  eyeYaw: number;
  eyePitch: number;
}

/**
 * Compute natural, non-robotic facial expression and posture targets across all Ivy states.
 */
export function computeAvatarPose(params: {
  elapsedSec: number;
  expression: AvatarExpressionState;
  speechEnergy: number;
  baselineSmile: number;
  reducedMotion: boolean;
  idleBreathing: boolean;
  gazeTracking: boolean;
  pointerX: number;
  pointerY: number;
}): AvatarFramePose {
  const {
    elapsedSec,
    expression,
    speechEnergy,
    baselineSmile,
    reducedMotion,
    idleBreathing,
    gazeTracking,
    pointerX,
    pointerY,
  } = params;

  // Periodic natural blink cycle (~every 4.3 seconds, ~150 ms duration).
  const blinkCycle = elapsedSec % 4.3;
  const eyeBlink =
    !reducedMotion && blinkCycle > 4.15 ? Math.sin(((blinkCycle - 4.15) / 0.15) * Math.PI) : 0;

  // Breathing & micro-sway disabled under reducedMotion.
  const breathAmp = !reducedMotion && idleBreathing ? 1 : 0;
  const spineBreathY = breathAmp * Math.sin(elapsedSec * 1.15) * 0.008;

  // Subtle saccadic eye wander when not cursor-tracking directly.
  const idleGazeX = reducedMotion ? 0 : Math.sin(elapsedSec * 0.42) * 0.035;
  const idleGazeY = reducedMotion ? 0 : Math.cos(elapsedSec * 0.31) * 0.02;
  const targetGazeX = gazeTracking ? Math.max(-0.22, Math.min(0.22, pointerX * 0.18)) : idleGazeX;
  const targetGazeY = gazeTracking ? Math.max(-0.15, Math.min(0.15, pointerY * 0.12)) : idleGazeY;

  if (expression === "listening") {
    const nod = reducedMotion ? 0 : Math.sin(elapsedSec * 1.8) * 0.02;
    return {
      eyeBlink,
      smileClose: baselineSmile + 0.08,
      smileOpen: 0.02,
      browUp: 0.14,
      browDown: 0,
      squint: 0.05,
      headRotX: 0.035 + nod,
      headRotY: targetGazeX * 0.35,
      headRotZ: reducedMotion ? 0 : Math.sin(elapsedSec * 0.55) * 0.025,
      neckRotX: 0.02,
      spineBreathY,
      eyeYaw: targetGazeX,
      eyePitch: targetGazeY,
    };
  }

  if (expression === "thinking") {
    return {
      eyeBlink,
      smileClose: baselineSmile * 0.5,
      smileOpen: 0,
      browUp: 0.06,
      browDown: 0.16,
      squint: 0.12,
      headRotX: -0.02,
      headRotY: reducedMotion ? -0.06 : -0.07 + Math.sin(elapsedSec * 0.7) * 0.03,
      headRotZ: reducedMotion ? 0.04 : 0.05 + Math.cos(elapsedSec * 0.6) * 0.02,
      neckRotX: -0.015,
      spineBreathY,
      eyeYaw: 0.14,
      eyePitch: 0.09,
    };
  }

  if (expression === "speaking") {
    const emphasis = reducedMotion ? 0 : speechEnergy * 0.035 * Math.sin(elapsedSec * 3.1);
    return {
      eyeBlink,
      smileClose: baselineSmile + 0.08,
      smileOpen: 0.05,
      browUp: 0.08 + speechEnergy * 0.18,
      browDown: 0,
      squint: 0.06,
      headRotX: emphasis,
      headRotY: targetGazeX * 0.4 + (reducedMotion ? 0 : Math.sin(elapsedSec * 1.2) * 0.025),
      headRotZ: reducedMotion ? 0 : Math.cos(elapsedSec * 0.9) * 0.02,
      neckRotX: 0.015,
      spineBreathY,
      eyeYaw: targetGazeX,
      eyePitch: targetGazeY,
    };
  }

  if (expression === "interrupted") {
    return {
      eyeBlink: 0,
      smileClose: baselineSmile * 0.6,
      smileOpen: 0,
      browUp: 0.24,
      browDown: 0,
      squint: 0,
      headRotX: -0.03,
      headRotY: targetGazeX * 0.25,
      headRotZ: 0,
      neckRotX: 0.01,
      spineBreathY: 0,
      eyeYaw: targetGazeX,
      eyePitch: targetGazeY,
    };
  }

  if (expression === "completed") {
    return {
      eyeBlink,
      smileClose: 0.36,
      smileOpen: 0.14,
      browUp: 0.1,
      browDown: 0,
      squint: 0.14,
      headRotX: reducedMotion ? 0.02 : 0.04,
      headRotY: targetGazeX * 0.3,
      headRotZ: 0.02,
      neckRotX: 0.01,
      spineBreathY,
      eyeYaw: targetGazeX,
      eyePitch: targetGazeY,
    };
  }

  // Idle state: gentle breathing, periodic blinking, calm neutral smile, subtle ambient drift.
  return {
    eyeBlink,
    smileClose: baselineSmile,
    smileOpen: 0,
    browUp: 0.02,
    browDown: 0,
    squint: 0.02,
    headRotX: breathAmp * Math.sin(elapsedSec * 0.7) * 0.015,
    headRotY: targetGazeX * 0.28 + (reducedMotion ? 0 : Math.sin(elapsedSec * 0.35) * 0.02),
    headRotZ: reducedMotion ? 0 : Math.cos(elapsedSec * 0.28) * 0.015,
    neckRotX: 0,
    spineBreathY,
    eyeYaw: targetGazeX,
    eyePitch: targetGazeY,
  };
}

const PREVIEW_CHAR_MAP: Record<string, VisemeId> = {
  a: "aa",
  e: "e",
  i: "ih",
  o: "oh",
  u: "uw",
  b: "mbp",
  p: "mbp",
  m: "mbp",
  f: "fv",
  v: "fv",
  s: "s",
  z: "s",
  c: "sh",
  k: "kg",
  g: "kg",
  t: "th",
  d: "th",
  n: "th",
  l: "th",
  r: "e",
};

/** Build deterministic timed phoneme cues from sample text for non-random UI preview playback. */
export function createDeterministicTextCues(text: string): TimedVisemeCue[] {
  const chars = text.toLowerCase().replace(/[^a-z ]/g, "");
  const cues: TimedVisemeCue[] = [];
  let t = 0;
  for (const ch of chars) {
    if (ch === " ") {
      cues.push({ startMs: t, endMs: t + 75, viseme: "sil", intensity: 0 });
      t += 75;
      continue;
    }
    const v = PREVIEW_CHAR_MAP[ch] ?? "ao";
    const dur = 85;
    cues.push({ startMs: t, endMs: t + dur, viseme: v, intensity: 0.68 });
    t += dur;
  }
  if (cues.length === 0) {
    cues.push({ startMs: 0, endMs: 120, viseme: "sil", intensity: 0 });
  }
  return cues;
}
