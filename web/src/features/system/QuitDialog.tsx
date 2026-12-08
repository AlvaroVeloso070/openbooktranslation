/**
 * Quit (E14-1): stops the local server from the sidebar menu or the command palette. While a
 * translation runs it asks first (the job is interrupted and picks up where it stopped the next
 * time the book is opened). Once the server is stopping, the shell shows {@link StoppedScreen}.
 */
import { BookOpenCheck, Loader2 } from 'lucide-react'
import { useState } from 'react'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { useT } from '@/i18n'
import { useServer } from '@/stores/server'
import { useUi, type Stopped } from '@/stores/ui'
import { quitNow } from './quit'

export function QuitDialog() {
  const open = useUi((s) => s.quitConfirmOpen)
  const [busy, setBusy] = useState(false)
  const t = useT()
  const close = () => useUi.getState().set({ quitConfirmOpen: false })
  const confirm = async () => {
    setBusy(true)
    await quitNow()
    setBusy(false)
  }
  return (
    <Dialog open={open} onOpenChange={(o) => !o && !busy && close()}>
      <DialogContent className="sm:max-w-md" showCloseButton={false}>
        <DialogHeader>
          <DialogTitle>{t.shell.quit.title}</DialogTitle>
          <DialogDescription>{t.shell.quit.description}</DialogDescription>
        </DialogHeader>
        <DialogFooter>
          <Button variant="ghost" onClick={close} disabled={busy}>
            {t.common.cancel}
          </Button>
          <Button variant="destructive" onClick={() => void confirm()} disabled={busy}>
            {busy && <Loader2 className="animate-spin" />} {t.shell.quit.quit}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

/** What the tab (or the app's own window) shows once the server has stopped (quit) or is being updated. */
export function StoppedScreen({ stopped }: { stopped: Stopped }) {
  const update = stopped.reason === 'update'
  const t = useT().shell.quit
  const appWindow = useServer((s) => s.health?.app_window === true)
  return (
    <main className="grid h-full place-items-center bg-background px-6" role="main">
      <div className="max-w-md text-center">
        <BookOpenCheck className="mx-auto size-10 text-primary" strokeWidth={1.4} />
        <h1 className="mt-4 font-book text-2xl">{update ? t.updating(stopped.version) : t.stopped}</h1>
        <p className="mt-2 text-[0.92rem] leading-relaxed text-muted-foreground">
          {update ? (appWindow ? t.updatingBodyWindow : t.updatingBody) : appWindow ? t.stoppedBodyWindow : t.stoppedBody}
        </p>
      </div>
    </main>
  )
}
