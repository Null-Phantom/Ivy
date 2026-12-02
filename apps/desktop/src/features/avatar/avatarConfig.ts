import type { VoiceGender } from "@ivy/contracts";
import type { AvatarQualityPreset, AvatarSizePreset } from "../../types/ui.js";

export interface AvatarAssetSpec {
  id: string;
  gender: VoiceGender;
  label: string;
  url: string;
  license: "MIT";
  upstreamAsset: string;
  attribution: string;
  baselineSmile: number;
}

export const AVATAR_ASSETS: Record<VoiceGender, AvatarAssetSpec> = {
  female: {
    id: "valid_white_f1_busi",
    gender: "female",
    label: "Ivy · Default Female",
    url: "/avatars/ivy-female.glb",
    license: "MIT",
    upstreamAsset: "VALID White_F_1_Busi (c-frame/valid-avatars-glb / UCF & Google VALID)",
    attribution: "Copyright (c) 2022 Tiffany Do (MIT License)",
    baselineSmile: 0.14,
  },
  male: {
    id: "valid_white_m1_busi",
    gender: "male",
    label: "Ivy · Alternative Male",
    url: "/avatars/ivy-male.glb",
    license: "MIT",
    upstreamAsset: "VALID White_M_1_Busi (c-frame/valid-avatars-glb / UCF & Google VALID)",
    attribution: "Copyright (c) 2022 Tiffany Do (MIT License)",
    baselineSmile: 0.12,
  },
};

export interface AvatarQualityConfig {
  dpr: [number, number];
  antialias: boolean;
  shadows: boolean;
  envIntensity: number;
  maxFps: number;
  label: string;
}

export const AVATAR_QUALITY_PROFILES: Record<AvatarQualityPreset, AvatarQualityConfig> = {
  low: {
    dpr: [1, 1],
    antialias: false,
    shadows: false,
    envIntensity: 0.55,
    maxFps: 30,
    label: "Battery / Low-End GPU",
  },
  balanced: {
    dpr: [1, 1.5],
    antialias: true,
    shadows: false,
    envIntensity: 0.78,
    maxFps: 60,
    label: "Balanced (Default)",
  },
  high: {
    dpr: [1, 2],
    antialias: true,
    shadows: true,
    envIntensity: 0.95,
    maxFps: 60,
    label: "High Fidelity",
  },
};

export const AVATAR_SIZE_CLASSES: Record<AvatarSizePreset, string> = {
  compact: "h-48",
  standard: "h-64",
  expanded: "h-80",
};

export function supportsWebGL(): boolean {
  if (typeof document === "undefined" || typeof navigator === "undefined") {
    return false;
  }
  if (/jsdom/i.test(navigator.userAgent)) {
    return false;
  }
  try {
    const canvas = document.createElement("canvas");
    const gl =
      canvas.getContext("webgl2", { failIfMajorPerformanceCaveat: false }) ??
      canvas.getContext("webgl", { failIfMajorPerformanceCaveat: false });
    return Boolean(gl);
  } catch {
    return false;
  }
}
