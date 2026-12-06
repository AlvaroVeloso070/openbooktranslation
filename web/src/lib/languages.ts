/**
 * BCP 47 language tags offered in the language pickers, with names from `Intl.DisplayNames`
 * (no data files, works offline), in the interface language. Any other well-formed tag can be
 * typed in.
 */
import { intlLocale, localized } from '@/i18n'

export const COMMON_LANGUAGE_TAGS = [
  'af',
  'ar',
  'bg',
  'bn',
  'ca',
  'cs',
  'cy',
  'da',
  'de',
  'el',
  'en',
  'en-GB',
  'en-US',
  'eo',
  'es',
  'es-419',
  'es-ES',
  'et',
  'eu',
  'fa',
  'fi',
  'fr',
  'fr-CA',
  'ga',
  'gl',
  'he',
  'hi',
  'hr',
  'hu',
  'hy',
  'id',
  'is',
  'it',
  'ja',
  'ka',
  'kk',
  'ko',
  'la',
  'lt',
  'lv',
  'mk',
  'ms',
  'mt',
  'nb',
  'nl',
  'nn',
  'pl',
  'pt',
  'pt-BR',
  'pt-PT',
  'ro',
  'ru',
  'sk',
  'sl',
  'sq',
  'sr',
  'sv',
  'sw',
  'ta',
  'th',
  'tl',
  'tr',
  'uk',
  'ur',
  'vi',
  'zh',
  'zh-Hans',
  'zh-Hant',
] as const

/** The same shape check as the server (`pipeline/config.py`). */
const TAG = /^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{1,8})*$/

export function isLanguageTag(value: string): boolean {
  return TAG.test(value) && value.toLowerCase() !== 'auto'
}

/** One `Intl.DisplayNames` per interface language (null where the runtime has none). */
const displayNames = new Map<string, Intl.DisplayNames | null>()

function namesIn(locale: string): Intl.DisplayNames | null {
  let names = displayNames.get(locale)
  if (names === undefined) {
    try {
      names = new Intl.DisplayNames([locale], { type: 'language' })
    } catch {
      names = null
    }
    displayNames.set(locale, names)
  }
  return names
}

/**
 * The language's name in the interface language ("Portuguese (Brazil)" for `pt-BR` in English,
 * "português (Brasil)" in Portuguese); the tag itself when the name is unknown.
 */
export function languageName(tag: string): string {
  try {
    return namesIn(intlLocale())?.of(tag) ?? tag
  } catch {
    return tag
  }
}

export interface LanguageOption {
  tag: string
  name: string
}

const optionsByLocale = new Map<string, LanguageOption[]>()

/** The common languages, named and sorted in the interface language. */
export function languageOptions(): LanguageOption[] {
  const locale = intlLocale()
  let options = optionsByLocale.get(locale)
  if (!options) {
    options = COMMON_LANGUAGE_TAGS.map((tag) => ({ tag, name: languageName(tag) })).sort((a, b) => a.name.localeCompare(b.name, locale))
    optionsByLocale.set(locale, options)
  }
  return options
}

/** {@link languageOptions} as a list that follows the interface language on every read. */
export const LANGUAGE_OPTIONS: LanguageOption[] = localized(() => languageOptions())

/** A sensible default target language: the browser's, unless it is the book's. */
export function defaultTargetLanguage(): string {
  const preferred = typeof navigator === 'undefined' ? 'en' : navigator.language || 'en'
  return isLanguageTag(preferred) ? preferred : 'en'
}
