/**
 * Quit (E14-1): stops the local server from the sidebar menu or the command palette. While a
 * translation runs it asks first (the job is interrupted and picks up where it stopped the next
 * time the book is opened). Once the server is stopping, the shell shows {@link StoppedScreen}.
 */
import { BookOpenCheck, Loader2 } from 'lucide-react'
import { useState } from 'react'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { useUi, type Stopped } from '@/stores/ui'
import { quitNow } from './quit'

export function QuitDialog() {
  const open = useUi((s) => s.quitConfirmOpen)
  const [busy, setBusy] = useState(false)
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
          <DialogTitle>Quit while a book is being translated?</DialogTitle>
          <DialogDescription>
            The translation stops now. Nothing already translated is lost: it continues from where it stopped when you open the book again.
          </DialogDescription>
        </DialogHeader>
        <DialogFooter>
          <Button variant="ghost" onClick={close} disabled={busy}>
            Cancel
          </Button>
          <Button variant="destructive" onClick={() => void confirm()} disabled={busy}>
            {busy && <Loader2 className="animate-spin" />} Quit
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

/** What the tab shows once the server has stopped (quit) or is being updated. */
export function StoppedScreen({ stopped }: { stopped: Stopped }) {
  const update = stopped.reason === 'update'
  return (
    <main className="grid h-full place-items-center bg-background px-6" role="main">
      <div className="max-w-md text-center">
        <BookOpenCheck className="mx-auto size-10 text-primary" strokeWidth={1.4} />
        <h1 className="mt-4 font-book text-2xl">
          {update ? `Updating${stopped.version ? ` to ${stopped.version}` : ''}…` : 'OpenBookTranslation has stopped'}
        </h1>
        <p className="mt-2 text-[0.92rem] leading-relaxed text-muted-foreground">
          {update
            ? 'The app closed to install the new version and opens again in a new tab when it is done. You can close this tab.'
            : 'You can close this tab. To open the app again, click OpenBookTranslation in your app menu, or run obt launch.'}
        </p>
      </div>
    </main>
  )
}
