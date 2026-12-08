/**
 * One-click add-ons and restart (ADR 0019): the UI never asks the user to run a command.
 *
 * An add-on (the `embed` or `pdf` extra) is installed the way an update is: the server starts a
 * helper and stops, the helper installs it, and the app opens again and says how it went
 * (`updateNotice.ts`). A restart (to apply a changed address) goes the same way, without uv.
 * Only an install made by the installer script can do this; any other gets a sentence, never a
 * command.
 */
import { useEffect, useState } from 'react'
import type { Messages } from '@/i18n'
import type { ApiError } from '@/lib/api/client'
import { useUi } from '@/stores/ui'
import { systemApi, type AddonName, type AddonsOut } from './systemApi'

/** An add-on's name as the UI says it (`embed`, `PDF`), or its id when unknown. */
export function addonName(shell: Messages['shell'], addon: string | null | undefined): string {
  const names: Record<string, string> = shell.addons.names
  return (addon ? names[addon] : undefined) ?? addon ?? ''
}

const ADDON_NAMES: readonly string[] = ['embed', 'pdf'] satisfies AddonName[]

/** Whether the server named an add-on this UI knows (a `missing_extra` error's `addon`). */
export function isAddon(name: string | null): name is AddonName {
  return name !== null && ADDON_NAMES.includes(name)
}

/** Install an add-on: the server stops, and the tab shows the "installing" screen. */
export async function installAddon(name: AddonName): Promise<boolean> {
  try {
    await systemApi.installAddon(name)
  } catch {
    return false // the client has shown the server's message
  }
  useUi.getState().set({ stopped: { reason: 'addon', addon: name }, settingsOpen: false, onboardingOpen: false, paletteOpen: false })
  return true
}

/** Restart the app: the server stops, and the tab shows the "restarting" screen. */
export async function restartApp(): Promise<boolean> {
  try {
    await systemApi.restart()
  } catch {
    return false
  }
  useUi.getState().set({ stopped: { reason: 'restart' }, settingsOpen: false, paletteOpen: false })
  return true
}

/** What this install can do by itself (`GET /api/system/addons`), asked once per mount. */
export function useAddons(): { addons: AddonsOut | null; error: string | null } {
  const [state, setState] = useState<{ addons: AddonsOut | null; error: string | null }>({ addons: null, error: null })
  useEffect(() => {
    let live = true
    systemApi.addons({ toast: false }).then(
      (addons) => live && setState({ addons, error: null }),
      (e: ApiError) => live && setState({ addons: null, error: e.message }),
    )
    return () => {
      live = false
    }
  }, [])
  return state
}
