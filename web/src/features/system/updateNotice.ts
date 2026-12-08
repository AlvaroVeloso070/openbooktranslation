/**
 * The toast after an update (E14-4) or an add-on install (ADR 0019): `obt launch --after-update`
 * tells the server how it went, and the first tab that opens says "Updated to X" or "The embed
 * add-on is installed" (or why it failed) once. With automatic
 * checks on, a newer release the app cannot install itself is announced once per version.
 */
import { useEffect } from 'react'
import { toast } from 'sonner'
import { getT } from '@/i18n'
import { useUi } from '@/stores/ui'
import { addonName } from './addons'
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
  const t = getT().shell.update
  const outcome = status.after_update
  if (outcome && !seen(NOTICE_KEY, outcome.at ?? `${outcome.old_version}>${outcome.new_version}`)) {
    if (outcome.action === 'addon') {
      const name = addonName(getT().shell, outcome.addon)
      if (outcome.ok) toast.success(t.addonInstalled(name))
      else toast.error(t.addonFailed(name), { description: t.addonFailedDetails(outcome.error ?? t.unknownError) })
    } else if (outcome.ok) toast.success(t.updatedTo(outcome.new_version ?? status.current))
    else toast.error(t.failed, { description: t.failedDetails(outcome.error ?? t.unknownError, status.current) })
  }
  if (status.auto && status.latest && !status.can_apply && !seen(AVAILABLE_KEY, status.latest)) {
    toast(t.available(status.latest), {
      action: { label: t.details, onClick: () => useUi.getState().openSettings('about') },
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
