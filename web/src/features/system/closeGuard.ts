/**
 * The app's own window (ADR 0018): `obt launch` opens the UI in a browser app window and stops
 * the server once the last one closes. While a translation runs, closing the window first asks
 * with the browser's own "Leave site?" prompt (its text cannot be changed). The translation
 * stops like with Quit and continues from where it stopped when the book is opened again.
 *
 * Browsers only show that prompt on a page the user has interacted with, which is always the
 * case for a translation started from the UI. A reload asks too.
 */
import { useEffect } from 'react'
import { useLibrary } from '@/stores/library'
import { useServer } from '@/stores/server'
import { useUi } from '@/stores/ui'
import { isTranslating } from './quit'

/** Whether the UI runs in the app's own window, whose closing stops the server. */
export const inAppWindow = (): boolean => useServer.getState().health?.app_window === true

/** Whether closing the window now should ask first. */
export function shouldConfirmClose(): boolean {
  return inAppWindow() && !useUi.getState().stopped && isTranslating(useLibrary.getState())
}

function onBeforeUnload(event: BeforeUnloadEvent) {
  if (!shouldConfirmClose()) return
  event.preventDefault()
  event.returnValue = '' // older Chromium versions only ask when this is set
}

/** Ask before the app window closes while a translation runs. */
export function useCloseGuard(): void {
  const appWindow = useServer((s) => s.health?.app_window === true)
  useEffect(() => {
    if (!appWindow) return
    window.addEventListener('beforeunload', onBeforeUnload)
    return () => window.removeEventListener('beforeunload', onBeforeUnload)
  }, [appWindow])
}
