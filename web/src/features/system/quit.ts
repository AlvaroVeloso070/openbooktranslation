/**
 * Quit (E14-1): stop the local server, asking first while a translation runs ({@link QuitDialog}).
 * In the app's own window (ADR 0018) the window then closes too.
 */
import { useLibrary, type LibraryState } from '@/stores/library'
import { useServer } from '@/stores/server'
import { useUi } from '@/stores/ui'
import { systemApi } from './systemApi'

/** Whether a book is being translated, as far as the library knows. */
export function isTranslating({ books, details }: Pick<LibraryState, 'books' | 'details'>): boolean {
  return books.some((b) => b.latest_job?.status === 'running') || details?.latest_job?.status === 'running'
}

export async function quitNow(): Promise<boolean> {
  try {
    await systemApi.quit()
  } catch {
    return false // the client has shown the server's message
  }
  useUi.getState().set({ stopped: { reason: 'quit' }, quitConfirmOpen: false, settingsOpen: false, paletteOpen: false })
  // A browser may refuse to close it (after the page navigated, say): the "stopped" screen then
  // stays, and it says the window can be closed.
  if (useServer.getState().health?.app_window) window.close()
  return true
}

/** "Quit": at once, or after asking when a translation is running. */
export function requestQuit(): void {
  if (isTranslating(useLibrary.getState())) useUi.getState().set({ quitConfirmOpen: true })
  else void quitNow()
}
