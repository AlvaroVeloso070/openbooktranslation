/** App-wide keyboard shortcuts, as in macOS apps (Ctrl on other systems). */
export type ShellShortcut = 'settings' | 'palette'

export function matchShortcut(e: Pick<KeyboardEvent, 'key' | 'metaKey' | 'ctrlKey' | 'altKey' | 'shiftKey'>): ShellShortcut | null {
  if (!(e.metaKey || e.ctrlKey) || e.altKey || e.shiftKey) return null
  if (e.key === ',') return 'settings'
  if (e.key.toLowerCase() === 'k') return 'palette'
  return null
}

/** The modifier key's symbol for hints: ⌘ on Apple systems, Ctrl elsewhere. */
export function modKey(platform: string = typeof navigator === 'undefined' ? '' : navigator.platform): string {
  return /mac|iphone|ipad/i.test(platform) ? '⌘' : 'Ctrl+'
}

/** Book files the import accepts (the server checks the extension and the magic bytes too). */
export const BOOK_EXTENSIONS = ['.epub', '.pdf', '.docx', '.md', '.markdown', '.txt'] as const
export const BOOK_ACCEPT = BOOK_EXTENSIONS.join(',')

export function isBookFile(name: string): boolean {
  const lower = name.toLowerCase()
  return BOOK_EXTENSIONS.some((ext) => lower.endsWith(ext))
}
