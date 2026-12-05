/** Transient UI state shared across the shell: which windows are open. Not persisted. */
import { create } from 'zustand'

export type SettingsSection = 'appearance' | 'engines' | 'translation' | 'quality' | 'ereaders' | 'advanced' | 'about'

interface UiState {
  settingsOpen: boolean
  settingsSection: SettingsSection
  /** Engine to show first when Settings opens on the Engines section. */
  settingsEngine: string | null
  paletteOpen: boolean
  /** A book file dropped or picked, waiting for the import sheet. */
  importFile: File | null
  openSettings: (section?: SettingsSection, engine?: string) => void
  set: (patch: Partial<Omit<UiState, 'set' | 'openSettings'>>) => void
}

export const useUi = create<UiState>()((set) => ({
  settingsOpen: false,
  settingsSection: 'appearance',
  settingsEngine: null,
  paletteOpen: false,
  importFile: null,
  openSettings: (section = 'appearance', engine) => set({ settingsOpen: true, settingsSection: section, settingsEngine: engine ?? null }),
  set: (patch) => set(patch),
}))

/** The id of the app-wide hidden file input (`AppShell`) that "Add book" clicks. */
export const ADD_BOOK_INPUT_ID = 'add-book-input'

/** Open the system file picker for a book. */
export function pickBookFile(): void {
  document.getElementById(ADD_BOOK_INPUT_ID)?.click()
}
