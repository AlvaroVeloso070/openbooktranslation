/** Transient UI state shared across the shell: which windows are open. Not persisted. */
import { create } from 'zustand'

/**
 * Why the local server is gone: the user quit, it stopped to install an update (E14) or an add-on,
 * or it restarts to apply a changed address (ADR 0019).
 */
export type Stopped = { reason: 'quit' } | { reason: 'update'; version: string | null } | { reason: 'addon'; addon: string } | { reason: 'restart' }

export type SettingsSection = 'appearance' | 'engines' | 'translation' | 'models' | 'quality' | 'ereaders' | 'advanced' | 'about'

interface UiState {
  settingsOpen: boolean
  settingsSection: SettingsSection
  /** Engine to show first when Settings opens on the Engines section. */
  settingsEngine: string | null
  paletteOpen: boolean
  /** A book file dropped or picked, waiting for the import sheet. */
  importFile: File | null
  /** "Quit" asks first because a translation is running. */
  quitConfirmOpen: boolean
  /** Set once the server was asked to stop: the shell shows a closing screen instead of the app. */
  stopped: Stopped | null
  /** The first-run assistant (E15-6): opened on first start, from Settings → Engines or the command palette. */
  onboardingOpen: boolean
  openSettings: (section?: SettingsSection, engine?: string) => void
  set: (patch: Partial<Omit<UiState, 'set' | 'openSettings'>>) => void
}

export const useUi = create<UiState>()((set) => ({
  settingsOpen: false,
  settingsSection: 'appearance',
  settingsEngine: null,
  paletteOpen: false,
  importFile: null,
  quitConfirmOpen: false,
  stopped: null,
  onboardingOpen: false,
  openSettings: (section = 'appearance', engine) => set({ settingsOpen: true, settingsSection: section, settingsEngine: engine ?? null }),
  set: (patch) => set(patch),
}))

/** The id of the app-wide hidden file input (`AppShell`) that "Add book" clicks. */
export const ADD_BOOK_INPUT_ID = 'add-book-input'

/** Open the system file picker for a book. */
export function pickBookFile(): void {
  document.getElementById(ADD_BOOK_INPUT_ID)?.click()
}
