/**
 * The toast after an update (E14-4): `obt launch --after-update` tells the server how the update
 * went, and the first tab that opens says "Updated to X" (or why it failed) once. With automatic
 * checks on, a newer release the app cannot install itself is announced once per version.
 */
import { useEffect } from 'react'
import { toast } from 'sonner'
import { useUi } from '@/stores/ui'
import { systemApi, type UpdateOut } from './systemApi'

/** `localStorage` key: the `at` of the last update outcome shown, so a reload does not repeat it. */
export const NOTICE_KEY = 'obt.updateNotice'
/** `localStorage` key: the newer version already announced. */
export const AVAILABLE_KEY = 'obt.updateAvailable'

function seen(key: string, value: string): boolean {
  try {
    if (localStorage.getItem(key) === value) return true
    localStorage.setItem(key, value)
  } catch {
    // No storage (private mode): show it, at worst once per page load.
  }
  return false
}

export function announce(status: UpdateOut): void {
  const outcome = status.after_update
  if (outcome && !seen(NOTICE_KEY, outcome.at ?? `${outcome.old_version}>${outcome.new_version}`)) {
    if (outcome.ok) toast.success(`Updated to ${outcome.new_version ?? status.current}`)
    else
      toast.error('The update did not work', {
        description: `${outcome.error ?? 'Unknown error'}. Still on ${status.current}; the details are in logs/update.log in the data folder.`,
      })
  }
  if (status.auto && status.latest && !status.can_apply && !seen(AVAILABLE_KEY, status.latest)) {
    toast(`OpenBookTranslation ${status.latest} is available`, {
      action: { label: 'Details', onClick: () => useUi.getState().openSettings('about') },
    })
  }
}

/** Ask once when the shell opens; failures stay silent (the About panel shows them). */
export function useUpdateNotice(): void {
  useEffect(() => {
    let live = true
    systemApi
      .update(false, { toast: false })
      .then((status) => live && announce(status))
      .catch(() => undefined)
    return () => {
      live = false
    }
  }, [])
}
