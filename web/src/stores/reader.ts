/**
 * How the preview sets the book: text size, typeface, line spacing, margins and one or two pages.
 * Kept in this browser's localStorage (`obt.reader`), like the appearance.
 */
import { create } from 'zustand'
import { createJSONStorage, persist } from 'zustand/middleware'

export interface ReaderPrefs {
  /** Percent of the book's own size. */
  fontSize: number
  typeface: 'publisher' | 'serif' | 'sans'
  lineHeight: number
  margin: 'narrow' | 'normal' | 'wide'
  /** One centred page, or two pages as an open book. */
  spread: 'single' | 'double'
}

export const DEFAULT_READER_PREFS: ReaderPrefs = { fontSize: 100, typeface: 'serif', lineHeight: 1.6, margin: 'normal', spread: 'single' }

export const READER_KEY = 'obt.reader'

interface ReaderPrefsState extends ReaderPrefs {
  set: (patch: Partial<ReaderPrefs>) => void
  reset: () => void
}

export const useReaderPrefs = create<ReaderPrefsState>()(
  persist(
    (set) => ({
      ...DEFAULT_READER_PREFS,
      set: (patch) => set(patch),
      reset: () => set(DEFAULT_READER_PREFS),
    }),
    {
      name: READER_KEY,
      version: 1,
      storage: createJSONStorage(() => localStorage),
      partialize: ({ fontSize, typeface, lineHeight, margin, spread }) => ({ fontSize, typeface, lineHeight, margin, spread }),
    },
  ),
)
