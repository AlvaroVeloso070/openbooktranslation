/**
 * BCP 47 language tags offered in the language pickers, with names from `Intl.DisplayNames`
 * (no data files, works offline). Any other well-formed tag can be typed in.
 */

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

let displayNames: Intl.DisplayNames | null | undefined

/** "Portuguese (Brazil)" for `pt-BR`; the tag itself when the name is unknown. */
export function languageName(tag: string): string {
  if (displayNames === undefined) {
    try {
      displayNames = new Intl.DisplayNames(['en'], { type: 'language' })
    } catch {
      displayNames = null
    }
  }
  try {
    return displayNames?.of(tag) ?? tag
  } catch {
    return tag
  }
}

export interface LanguageOption {
  tag: string
  name: string
}

export const LANGUAGE_OPTIONS: LanguageOption[] = COMMON_LANGUAGE_TAGS.map((tag) => ({
  tag,
  name: languageName(tag),
})).sort((a, b) => a.name.localeCompare(b.name))

/** Options whose tag or name contains `query` (case-insensitive). */
export function searchLanguages(query: string): LanguageOption[] {
  const q = query.trim().toLowerCase()
  if (!q) return LANGUAGE_OPTIONS
  return LANGUAGE_OPTIONS.filter((o) => o.tag.toLowerCase().includes(q) || o.name.toLowerCase().includes(q))
}

/** A sensible default target language: the browser's, unless it is the book's. */
export function defaultTargetLanguage(): string {
  const preferred = typeof navigator === 'undefined' ? 'en' : navigator.language || 'en'
  return isLanguageTag(preferred) ? preferred : 'en'
}
