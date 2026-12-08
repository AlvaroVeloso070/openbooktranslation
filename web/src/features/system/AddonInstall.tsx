/** The install action of a missing add-on (ADR 0019): an Install button, or a sentence; never a command. */
import { Download as DownloadIcon, Loader2 } from 'lucide-react'
import { useState } from 'react'
import { Button } from '@/components/ui/button'
import { useT } from '@/i18n'
import { formatBytes } from '@/lib/format'
import { useLibrary } from '@/stores/library'
import { installAddon, useAddons } from './addons'
import { isTranslating } from './quit'
import type { AddonName } from './systemApi'

/**
 * The install action of a missing add-on: its size and an Install button, or, when this copy of
 * the app cannot add it, a sentence. `busy` (a download running) disables the button, like a
 * translation does: installing restarts the app.
 */
export function AddonInstall({ name, busy = false }: { name: AddonName; busy?: boolean }) {
  const t = useT().shell.addons
  const { addons, error } = useAddons()
  const translating = useLibrary(isTranslating)
  const [installing, setInstalling] = useState(false)
  if (error) return null
  if (!addons) return <Loader2 className="mt-2 size-4 animate-spin text-muted-foreground" aria-label={t.checking} />
  if (!addons.can_install) return <p className="mt-1 text-[0.82rem] leading-relaxed text-muted-foreground">{t.byHand}</p>
  const size = addons.addons.find((a) => a.name === name)?.size
  const blocked = translating ? t.translating : busy ? t.busy : null
  const install = async () => {
    setInstalling(true)
    if (!(await installAddon(name))) setInstalling(false)
  }
  return (
    <div className="mt-2 flex items-center justify-between gap-4">
      <p className="text-[0.82rem] leading-relaxed text-muted-foreground">{blocked ?? (size ? t.note(formatBytes(size)) : null)}</p>
      <Button size="sm" className="shrink-0" onClick={() => void install()} disabled={installing || blocked !== null}>
        {installing ? <Loader2 className="animate-spin" /> : <DownloadIcon />} {t.install}
      </Button>
    </div>
  )
}
