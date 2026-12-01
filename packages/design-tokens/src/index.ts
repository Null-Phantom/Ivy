/**
 * Ivy Design Tokens — Dark-first calm AI companion system with a light theme counterpart.
 * Shared semantic tokens for Colors, Typography, Spacing, Radii, Shadows, Motion, and Breakpoints.
 */

export type IvyThemeMode = "dark" | "light" | "system";
export type ResolvedIvyTheme = "dark" | "light";

export const ivyThemePalettes = {
  dark: {
    canvas: "#09090d",
    surface: "#0f1118",
    surfaceElevated: "#161822",
    surfaceSubtle: "#1b1e2b",
    border: "rgba(255, 255, 255, 0.08)",
    borderStrong: "rgba(255, 255, 255, 0.14)",
    textPrimary: "#f3f4f8",
    textSecondary: "#a1a7bc",
    textMuted: "#6f758a",
    accent: "#8b7cf6",
    accentHover: "#9d90f8",
    accentSoft: "rgba(139, 124, 246, 0.14)",
    accentBorder: "rgba(167, 155, 255, 0.34)",
    accentForeground: "#ffffff",
    statusSuccess: "#34d399",
    statusSuccessSoft: "rgba(52, 211, 153, 0.12)",
    statusWarning: "#fbbf24",
    statusWarningSoft: "rgba(251, 191, 36, 0.12)",
    statusDanger: "#f87171",
    statusDangerSoft: "rgba(248, 113, 113, 0.14)",
    statusObserving: "#c084fc",
    statusObservingSoft: "rgba(192, 132, 252, 0.14)",
  },
  light: {
    canvas: "#f7f7fb",
    surface: "#ffffff",
    surfaceElevated: "#fdfdff",
    surfaceSubtle: "#eff0f6",
    border: "rgba(17, 19, 26, 0.09)",
    borderStrong: "rgba(17, 19, 26, 0.16)",
    textPrimary: "#11131a",
    textSecondary: "#4d5466",
    textMuted: "#737a8e",
    accent: "#6c5ae6",
    accentHover: "#5b48d9",
    accentSoft: "rgba(108, 90, 230, 0.10)",
    accentBorder: "rgba(108, 90, 230, 0.28)",
    accentForeground: "#ffffff",
    statusSuccess: "#059669",
    statusSuccessSoft: "rgba(5, 150, 105, 0.10)",
    statusWarning: "#b45309",
    statusWarningSoft: "rgba(180, 83, 9, 0.10)",
    statusDanger: "#dc2626",
    statusDangerSoft: "rgba(220, 38, 38, 0.10)",
    statusObserving: "#7c3aed",
    statusObservingSoft: "rgba(124, 58, 237, 0.10)",
  },
} as const;

export const ivyColors = ivyThemePalettes.dark;

export const ivyTypography = {
  fontSans:
    '"Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", sans-serif',
  fontMono: '"JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace',
  scale: {
    display: { size: "1.875rem", lineHeight: "2.375rem", letterSpacing: "-0.025em", weight: 600 },
    h1: { size: "1.375rem", lineHeight: "1.875rem", letterSpacing: "-0.02em", weight: 600 },
    h2: { size: "1.0625rem", lineHeight: "1.5rem", letterSpacing: "-0.015em", weight: 600 },
    h3: { size: "0.9375rem", lineHeight: "1.375rem", letterSpacing: "-0.01em", weight: 600 },
    body: { size: "0.9375rem", lineHeight: "1.55rem", letterSpacing: "0em", weight: 400 },
    bodySm: { size: "0.8125rem", lineHeight: "1.25rem", letterSpacing: "0em", weight: 400 },
    caption: { size: "0.75rem", lineHeight: "1rem", letterSpacing: "0.01em", weight: 500 },
  },
} as const;

export const ivySpacing = {
  xs: "0.25rem",
  sm: "0.5rem",
  md: "0.75rem",
  lg: "1rem",
  xl: "1.5rem",
  "2xl": "2rem",
  "3xl": "3rem",
  sidebarExpandedPx: 232,
  sidebarCollapsedPx: 72,
  contentMaxPx: 880,
} as const;

export const ivyRadii = {
  sm: "0.5rem",
  md: "0.75rem",
  lg: "1rem",
  xl: "1.25rem",
  "2xl": "1.5rem",
  pill: "9999px",
} as const;

export const ivyShadows = {
  dark: {
    soft: "0 1px 2px rgba(0, 0, 0, 0.35), 0 8px 24px rgba(0, 0, 0, 0.28)",
    elevated: "0 12px 32px rgba(0, 0, 0, 0.45), 0 1px 0 rgba(255, 255, 255, 0.04) inset",
    halo: "0 0 48px rgba(139, 124, 246, 0.14)",
  },
  light: {
    soft: "0 1px 2px rgba(17, 19, 26, 0.05), 0 8px 24px rgba(17, 19, 26, 0.06)",
    elevated: "0 12px 32px rgba(17, 19, 26, 0.10), 0 1px 0 rgba(255, 255, 255, 0.8) inset",
    halo: "0 0 40px rgba(108, 90, 230, 0.10)",
  },
} as const;

export const ivyMotion = {
  durationFastMs: 140,
  durationBaseMs: 220,
  durationSlowMs: 360,
  easeCalm: [0.22, 1, 0.36, 1] as const,
} as const;

export const ivyBreakpoints = {
  compact: 768,
  standard: 1024,
  wide: 1280,
} as const;

export const ivyDesignTokens = {
  colors: ivyThemePalettes,
  typography: ivyTypography,
  spacing: ivySpacing,
  radii: ivyRadii,
  shadows: ivyShadows,
  motion: ivyMotion,
  breakpoints: ivyBreakpoints,
} as const;
