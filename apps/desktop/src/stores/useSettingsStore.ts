import { create } from "zustand";
import {
  DEFAULT_SETTINGS,
  loadPersistedSettings,
  savePersistedSettings,
} from "../services/settingsPersistence.js";
import type { IvySettingsState, SettingsCategory } from "../types/ui.js";

interface SettingsStoreState {
  settings: IvySettingsState;
  activeCategory: SettingsCategory;
  setActiveCategory: (category: SettingsCategory) => void;
  updateSettings: (patch: Partial<IvySettingsState>) => void;
  resetDefaults: () => void;
}

export const useSettingsStore = create<SettingsStoreState>((set) => ({
  settings: loadPersistedSettings(),
  activeCategory: "general",

  setActiveCategory: (activeCategory) => set({ activeCategory }),

  updateSettings: (patch) =>
    set((state) => {
      const next = { ...state.settings, ...patch };
      savePersistedSettings(next);
      return { settings: next };
    }),

  resetDefaults: () => {
    savePersistedSettings(DEFAULT_SETTINGS);
    set({ settings: DEFAULT_SETTINGS });
  },
}));
