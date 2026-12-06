/**
 * The interface's translations. Components read their text with {@link useT}, which also
 * re-renders them when the language changes:
 *
 *     const t = useT()
 *     <h1>{t.library.title}</h1>
 *     <p>{t.library.books(count)}</p>
 *
 * Code outside React (stores, toasts, formatting helpers) uses {@link getT} and
 * {@link intlLocale}; a component showing what they return should call `useT()` so it follows a
 * change of language. Text that comes from the server (error messages, engine statuses) is
 * shown as the server wrote it.
 */
import { useLayoutEffect } from 'react'
import { INTL_LOCALE, useLocale, type Locale } from './locale'
import { MESSAGES, type Messages } from './messages'

export { detectLocale, INTL_LOCALE, isLocale, LOCALE_KEY, LOCALE_NAMES, LOCALES, useLocale, type Locale } from './locale'
export type { Messages } from './messages'

/** The interface text in `locale`. */
export function messagesFor(locale: Locale): Messages {
  return MESSAGES[locale]
}

/** The interface text in the current language (re-renders the component when it changes). */
export function useT(): Messages {
  return MESSAGES[useLocale((s) => s.locale)]
}

/** The interface text in the current language, outside React. */
export function getT(): Messages {
  return MESSAGES[useLocale.getState().locale]
}

/** The `Intl` locale of the current language ("pt-BR" for Portuguese), outside React. */
export function intlLocale(): string {
  return INTL_LOCALE[useLocale.getState().locale]
}

/**
 * A lookup table whose text follows the current language, for exported constants that other
 * modules index (`BOOK_FORMAT_LABEL[format]`): each read goes to `pick(getT())`, so the table
 * keeps its name and type while its words change with the language.
 *
 *     export const CHECK_LABELS: Record<CheckName, string> = localized((t) => t.lib.checks)
 */
export function localized<T extends object>(pick: (t: Messages) => T): T {
  const current = () => pick(getT())
  return new Proxy({} as T, {
    get: (_, key) => Reflect.get(current(), key),
    has: (_, key) => Reflect.has(current(), key),
    ownKeys: () => Reflect.ownKeys(current()),
    getOwnPropertyDescriptor: (_, key) => {
      const descriptor = Reflect.getOwnPropertyDescriptor(current(), key)
      return descriptor && { ...descriptor, configurable: true }
    },
  })
}

/** Keeps `<html lang>` in step with the interface language (screen readers, hyphenation). */
export function useApplyLocale(): void {
  const locale = useLocale((s) => s.locale)
  useLayoutEffect(() => {
    document.documentElement.lang = INTL_LOCALE[locale]
  }, [locale])
}
