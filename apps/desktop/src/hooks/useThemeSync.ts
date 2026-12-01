import { useEffect } from "react";
import type { IvyThemeMode, ResolvedIvyTheme } from "@ivy/design-tokens";

function resolveTheme(mode: IvyThemeMode): ResolvedIvyTheme {
  if (mode === "dark" || mode === "light") return mode;
  if (typeof window !== "undefined" && typeof window.matchMedia === "function") {
    return window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
  }
  return "dark";
}

export function useThemeSync(mode: IvyThemeMode, reducedMotion: boolean): ResolvedIvyTheme {
  const resolved = resolveTheme(mode);

  useEffect(() => {
    const root = document.documentElement;
    root.setAttribute("data-theme", resolved);
    root.classList.toggle("dark", resolved === "dark");
    root.setAttribute("data-reduced-motion", reducedMotion ? "true" : "false");

    if (mode !== "system" || typeof window.matchMedia !== "function") {
      return;
    }

    const media = window.matchMedia("(prefers-color-scheme: light)");
    const listener = () => {
      const next = media.matches ? "light" : "dark";
      root.setAttribute("data-theme", next);
      root.classList.toggle("dark", next === "dark");
    };
    media.addEventListener("change", listener);
    return () => media.removeEventListener("change", listener);
  }, [mode, reducedMotion, resolved]);

  return resolved;
}
