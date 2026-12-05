import { modKey } from '@/app/shortcuts'

const apple = modKey() === '⌘'

/** The Review screen's shortcuts as this system writes them (⌘↵ and ⌥R on a Mac). */
export const keys = {
  save: apple ? '⌘↵' : 'Ctrl+↵',
  retranslate: apple ? '⌥R' : 'Alt+R',
}
