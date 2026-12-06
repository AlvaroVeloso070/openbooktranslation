/**
 * Every namespace of interface text. A namespace is one file with the same keys in each
 * language (`defineMessages`); add new text to the namespace of the screen that shows it.
 */
import { LOCALES, type Locale } from '../locale'
import book from './book'
import common from './common'
import exportNs from './export'
import lib from './lib'
import library from './library'
import onboarding from './onboarding'
import preview from './preview'
import review from './review'
import settings from './settings'
import shell from './shell'
import translate from './translate'

const NAMESPACES = { common, shell, lib, settings, onboarding, library, book, export: exportNs, translate, review, preview }

type Namespaces = typeof NAMESPACES
export type Messages = { [K in keyof Namespaces]: Namespaces[K]['en'] }

function build(locale: Locale): Messages {
  return Object.fromEntries(Object.entries(NAMESPACES).map(([name, ns]) => [name, ns[locale]])) as Messages
}

export const MESSAGES = Object.fromEntries(LOCALES.map((l) => [l, build(l)])) as Record<Locale, Messages>
