/**
 * The language of the interface: English, Portuguese (Brazil) or Spanish. Kept in this browser's
 * localStorage (`obt.locale`), like the appearance. Until the user picks one (the first-run
 * assistant's welcome step, or Settings → Appearance), it follows the browser's languages.
 *
 * This is the language of the app itself, not of the books: a book's source and target languages
 * are its own settings.
 */
import { create } from 'zustand'
import { createJSONStorage, persist } from 'zustand/middleware'

export const LOCALES = ['en', 'pt', 'es'] as const
export type Locale = (typeof LOCALES)[number]

/** Each language named in itself, as the pickers show it (never translated). */
export const LOCALE_NAMES: Record<Locale, string> = { en: 'English', pt: 'Português', es: 'Español' }

/** The tag `Intl` formats dates, numbers and language names with. */
export const INTL_LOCALE: Record<Locale, string> = { en: 'en', pt: 'pt-BR', es: 'es' }

export const LOCALE_KEY = 'obt.locale'

export function isLocale(value: unknown): value is Locale {
  return typeof value === 'string' && (LOCALES as readonly string[]).includes(value)
}

/** The first of the browser's languages the app speaks ("pt-PT" → pt, "es-MX" → es), else English. */
export function detectLocale(languages: readonly string[] = typeof navigator === 'undefined' ? [] : (navigator.languages ?? [navigator.language])): Locale {
  for (const tag of languages) {
    const base = tag?.toLowerCase().split('-')[0]
    if (isLocale(base)) return base
  }
  return 'en'
}

interface LocaleState {
  locale: Locale
  /** Whether the user chose the language (rather than it following the browser). */
  chosen: boolean
  setLocale: (locale: Locale) => void
  /** Back to the browser's language, not chosen (tests). */
  reset: () => void
}

export const useLocale = create<LocaleState>()(
  persist(
    (set) => ({
      locale: detectLocale(),
      chosen: false,
      setLocale: (locale) => set({ locale, chosen: true }),
      reset: () => set({ locale: detectLocale(), chosen: false }),
    }),
    {
      name: LOCALE_KEY,
      version: 1,
      // Storage can be unavailable (private mode); the choice then lasts for the page only.
      storage: createJSONStorage(() => localStorage),
      partialize: ({ locale, chosen }) => ({ locale, chosen }),
      // A stored value the app no longer knows falls back to the browser's language.
      merge: (persisted, current) => {
        const saved = (persisted ?? {}) as Partial<LocaleState>
        return isLocale(saved.locale) ? { ...current, locale: saved.locale, chosen: !!saved.chosen } : current
      },
    },
  ),
)
