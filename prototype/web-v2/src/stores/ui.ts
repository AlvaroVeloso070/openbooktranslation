import { create } from 'zustand'

export type SettingsSection = 'general' | 'engines' | 'translation' | 'quality' | 'ereaders' | 'advanced' | 'about'

interface UiState {
  settingsOpen: boolean
  settingsSection: SettingsSection
  /** Engine to show first when Settings opens on the Engines section. */
  settingsEngine: string | null
  paletteOpen: boolean
  /** A file dropped or picked, waiting for the import sheet. */
  importFile: { name: string; size: number } | null
  openSettings: (section?: SettingsSection, engine?: string) => void
  set: (patch: Partial<Omit<UiState, 'set' | 'openSettings'>>) => void
}

export const useUi = create<UiState>()((set) => ({
  settingsOpen: false,
  settingsSection: 'general',
  settingsEngine: null,
  paletteOpen: false,
  importFile: null,
  openSettings: (section = 'general', engine) => set({ settingsOpen: true, settingsSection: section, settingsEngine: engine ?? null }),
  set: (patch) => set(patch),
}))
