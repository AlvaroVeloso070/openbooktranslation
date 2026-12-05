/** How the reader sets the book: the text settings plus the theme's page colours. */
import type { ReaderPrefs } from '@/stores/reader'
// The book's pages are `blob:` documents, where a relative URL means nothing: the reader's
// typefaces go in by absolute URL (the same files the app uses, so they come from the cache).
import interUrl from '@fontsource-variable/inter/files/inter-latin-wght-normal.woff2?url'
import literataItalicUrl from '@fontsource-variable/literata/files/literata-latin-opsz-italic.woff2?url'
import literataNormalUrl from '@fontsource-variable/literata/files/literata-latin-opsz-normal.woff2?url'

const absolute = (url: string) => (typeof location === 'undefined' ? url : new URL(url, location.href).href)

export interface ReaderLook extends ReaderPrefs {
  colors: { bg: string; fg: string; muted: string; link: string }
  /** The theme: the pages use the same colour scheme as the app, or the browser paints them an opaque backdrop. */
  scheme: 'dark' | 'light'
}

/** A comfortable line length, kept as the text grows. */
export function measure(fontSize: number): number {
  return Math.round(660 * Math.max(1, fontSize / 100))
}

export const FONTS = {
  publisher: null,
  serif: '"Literata Variable", Literata, Georgia, serif',
  sans: '-apple-system, BlinkMacSystemFont, "Inter Variable", system-ui, sans-serif',
} as const

export const MARGINS = { narrow: 24, normal: 44, wide: 72 } as const

/** The stylesheet the paginator puts in each page. The page stays transparent: the reader draws the paper. */
export function bookCss(look: ReaderLook): string {
  const font = FONTS[look.typeface]
  return `
    @font-face { font-family: "Literata Variable"; font-style: normal; font-weight: 200 900; src: url("${absolute(literataNormalUrl)}") format("woff2"); }
    @font-face { font-family: "Literata Variable"; font-style: italic; font-weight: 200 900; src: url("${absolute(literataItalicUrl)}") format("woff2"); }
    @font-face { font-family: "Inter Variable"; font-style: normal; font-weight: 100 900; src: url("${absolute(interUrl)}") format("woff2"); }
    html { color-scheme: ${look.scheme} !important; }
    html, body { background: transparent !important; color: ${look.colors.fg} !important; }
    html { font-size: ${look.fontSize}% !important; }
    body * { color: inherit !important; }
    ${font ? `body, body p, body h1, body h2, body h3, body li { font-family: ${font} !important; }` : ''}
    p, li, blockquote { line-height: ${look.lineHeight} !important; }
    a, a * { color: ${look.colors.link} !important; }
    ::selection { background: ${look.colors.link}40; }
  `
}

/** The text style of the views we draw ourselves (side by side, plain text). */
export function textStyle(look: ReaderLook): { fontFamily: string; fontSize: string; lineHeight: number } {
  return { fontFamily: FONTS[look.typeface] ?? FONTS.serif, fontSize: `${(1.06 * look.fontSize) / 100}rem`, lineHeight: look.lineHeight }
}

/** Side padding of the views we draw ourselves. */
export const PADDING = { narrow: '2rem', normal: '4rem', wide: '7rem' } as const
