import { Loader2 } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { getT, useT } from '@/i18n'
import type { LibraryBook } from '@/lib/api/types'
import { shownTitle } from '@/lib/bookTitle'
import { useLibrary } from '@/stores/library'

/** Asks before deleting a book; the server refuses (409, shown as a toast) while a job runs. */
export function DeleteBookDialog({ book, onClose }: { book: LibraryBook | null; onClose: () => void }) {
  const [busy, setBusy] = useState(false)
  const t = useT()
  const confirm = async () => {
    if (!book) return
    setBusy(true)
    try {
      await useLibrary.getState().remove(book.slug)
      toast(getT().library.delete.deleted(shownTitle(book)))
      onClose()
    } catch {
      // The client has shown the server's message.
    } finally {
      setBusy(false)
    }
  }
  return (
    <Dialog open={!!book} onOpenChange={(open) => !open && !busy && onClose()}>
      <DialogContent className="sm:max-w-md" showCloseButton={false}>
        <DialogHeader>
          <DialogTitle>{t.library.delete.title(book ? shownTitle(book) : '')}</DialogTitle>
          <DialogDescription>{t.library.delete.text}</DialogDescription>
        </DialogHeader>
        <DialogFooter>
          <Button variant="ghost" onClick={onClose} disabled={busy}>
            {t.common.cancel}
          </Button>
          <Button variant="destructive" onClick={confirm} disabled={busy}>
            {busy && <Loader2 className="animate-spin" />} {t.common.delete}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
