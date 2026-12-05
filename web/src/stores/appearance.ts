/**
 * How the app looks: theme, accent colour, interface size and reduced motion. Kept in this
 * browser's localStorage (`obt.appearance`); `index.html` reads the same key before the first
 * paint, so keep its shape in step with the inline script there.
 *
 * Settings that belong to the server (engines, defaults for new books, the API key) are not here:
 * they go through `/api/settings` and the engine routes (E12), and the API key is never stored in
 * the browser.
 */
import { create } from 'zustand'
import { createJSONStorage, persist } from 'zustand/middleware'

export type ThemeMode = 'dark' | 'light' | 'system'
export type Accent = 'violet' | 'blue' | 'teal' | 'green' | 'amber' | 'rose'
export type Scale = 'small' | 'medium' | 'large'

export interface Appearance {
  theme: ThemeMode
  accent: Accent
  scale: Scale
  reduceMotion: boolean
}

export const DEFAULT_APPEARANCE: Appearance = { theme: 'dark', accent: 'violet', scale: 'medium', reduceMotion: false }

export const APPEARANCE_KEY = 'obt.appearance'

interface AppearanceState extends Appearance {
  set: (patch: Partial<Appearance>) => void
  reset: () => void
}

export const useAppearance = create<AppearanceState>()(
  persist(
    (set) => ({
      ...DEFAULT_APPEARANCE,
      set: (patch) => set(patch),
      reset: () => set(DEFAULT_APPEARANCE),
    }),
    {
      name: APPEARANCE_KEY,
      version: 1,
      // Storage can be unavailable (private mode); the settings then last for the page only.
      storage: createJSONStorage(() => localStorage),
      partialize: ({ theme, accent, scale, reduceMotion }) => ({ theme, accent, scale, reduceMotion }),
    },
  ),
)
