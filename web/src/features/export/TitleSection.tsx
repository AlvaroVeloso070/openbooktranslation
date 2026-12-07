/**
 * The book's title and authors in the target language (E16), at the top of the Export screen.
 *
 * They go inside the EPUB and Word exports and name every export ("<Title> - <Authors>.epub").
 * The engine suggests them when the book is added (or, failing that, when a job starts); the
 * library and the book's screens show them. Here the user can edit them (`PUT`), ask
 * the engine again (`POST .../suggest`, which asks before replacing an edit) or go back to the
 * original title (`DELETE`). The values come with the book (`ProjectOut.metadata`), so every
 * change reloads the book.
 */
import { Loader2, Pencil, Plus, RotateCcw, Sparkles, X } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { getT, useT } from '@/i18n'
import { ApiError, api, reportError } from '@/lib/api/client'
import type { BookMetadataOut, OutputFormat, ProjectOut } from '@/lib/api/types'
import { languageName } from '@/lib/languages'
import { cn } from '@/lib/utils'
import { exportExtension } from './fileName'

/** The server's limits (`BookMetadataIn`). */
const MAX_TITLE = 500
const MAX_AUTHOR = 300
const MAX_AUTHORS = 20

type Working = 'save' | 'suggest' | 'reset' | null

export function TitleSection({
  book,
  reload,
  format,
  busy,
}: {
  book: ProjectOut
  reload: () => Promise<ProjectOut | null>
  /** The format picked on the screen: the file name shown ends with its extension. */
  format: OutputFormat
  /** An export is being built. */
  busy: boolean
}) {
  const tt = useT()
  const t = tt.export.title
  const metadata = book.metadata
  const [editing, setEditing] = useState(false)
  const [working, setWorking] = useState<Working>(null)
  const [confirmReplace, setConfirmReplace] = useState(false)
  const disabled = busy || working !== null

  const suggest = async (replaceEdit: boolean) => {
    setWorking('suggest')
    try {
      const out = await api.suggestMetadata(book.slug, replaceEdit, { toast: false })
      setConfirmReplace(false)
      await reload()
      toast(getT().export.title.suggested, { description: `“${out.title}”` })
    } catch (error) {
      if (error instanceof ApiError && error.code === 'metadata_edited') setConfirmReplace(true)
      else {
        setConfirmReplace(false)
        reportError(error)
      }
    } finally {
      setWorking(null)
    }
  }

  const reset = async () => {
    setWorking('reset')
    try {
      await api.resetMetadata(book.slug)
      await reload()
      const done = getT().export.title
      toast(done.reset, { description: done.resetText })
    } catch {
      // The toast says why.
    } finally {
      setWorking(null)
    }
  }

  const save = async (title: string, authors: string[]) => {
    setWorking('save')
    try {
      await api.saveMetadata(book.slug, { title, authors })
      await reload()
      setEditing(false)
      const done = getT().export.title
      toast(done.saved, { description: done.savedText })
    } catch {
      // The toast says why.
    } finally {
      setWorking(null)
    }
  }

  return (
    <section className="mt-9" aria-labelledby="ex-title-heading">
      <h3 id="ex-title-heading" className="mb-3 text-[0.95rem] font-semibold">
        {t.heading(languageName(metadata.language))}
      </h3>
      <div className="rounded-xl border border-border bg-card/40 p-4" data-testid="title-card">
        {editing ? (
          <TitleForm metadata={metadata} saving={working === 'save'} disabled={disabled} onSave={save} onCancel={() => setEditing(false)} />
        ) : (
          <>
            <div className="flex items-start gap-3">
              <div className="min-w-0 flex-1">
                <p className="font-book text-[1.2rem] leading-snug" data-testid="metadata-title">
                  {metadata.title}
                </p>
                <p className={cn('mt-0.5 text-[0.9rem]', metadata.authors.length > 0 ? 'text-muted-foreground' : 'text-faint')} data-testid="metadata-authors">
                  {metadata.authors.length > 0 ? metadata.authors.join(', ') : t.noAuthor}
                </p>
              </div>
              <span
                className={cn(
                  'shrink-0 rounded-full px-2 py-0.5 text-[0.75rem]',
                  metadata.origin === 'user' ? 'bg-tint text-primary' : 'bg-foreground/[0.05] text-muted-foreground',
                )}
                data-testid="metadata-origin"
              >
                {t.origins[metadata.origin ?? 'none']}
              </span>
            </div>
            <p className="mt-3 break-all text-[0.82rem] text-muted-foreground" data-testid="metadata-file-name">
              {t.filesNamed(`${metadata.file_stem}${exportExtension(format)}`)}
            </p>
            <div className="mt-3 flex flex-wrap gap-2">
              <Button size="sm" variant="outline" onClick={() => setEditing(true)} disabled={disabled}>
                <Pencil /> {tt.common.edit}
              </Button>
              <Button size="sm" variant="ghost" onClick={() => void suggest(false)} disabled={disabled}>
                {working === 'suggest' ? <Loader2 className="animate-spin" /> : <Sparkles />} {t.suggest}
              </Button>
              {metadata.origin !== null && (
                <Button size="sm" variant="ghost" onClick={() => void reset()} disabled={disabled}>
                  {working === 'reset' ? <Loader2 className="animate-spin" /> : <RotateCcw />} {t.useOriginal}
                </Button>
              )}
            </div>
          </>
        )}
      </div>

      <Dialog open={confirmReplace} onOpenChange={(open) => !open && working === null && setConfirmReplace(false)}>
        <DialogContent className="sm:max-w-md" showCloseButton={false}>
          <DialogHeader>
            <DialogTitle>{t.replaceTitle}</DialogTitle>
            <DialogDescription>{t.replaceText(metadata.title)}</DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="ghost" onClick={() => setConfirmReplace(false)} disabled={working !== null}>
              {t.keepEdit}
            </Button>
            <Button onClick={() => void suggest(true)} disabled={working !== null}>
              {working === 'suggest' && <Loader2 className="animate-spin" />} {t.replace}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </section>
  )
}

/** The title and the authors, one input each; blank authors are dropped on save. */
function TitleForm({
  metadata,
  saving,
  disabled,
  onSave,
  onCancel,
}: {
  metadata: BookMetadataOut
  saving: boolean
  disabled: boolean
  onSave: (title: string, authors: string[]) => Promise<void>
  onCancel: () => void
}) {
  const tt = useT()
  const t = tt.export.title
  const [title, setTitle] = useState(metadata.title)
  const [authors, setAuthors] = useState<string[]>(metadata.authors.length > 0 ? metadata.authors : [''])
  const trimmed = title.trim()
  const titleProblem = trimmed === '' ? t.enterTitle : null

  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (titleProblem || disabled) return
    void onSave(
      trimmed,
      authors.map((a) => a.trim()).filter((a) => a !== ''),
    )
  }

  const setAuthor = (i: number, value: string) => setAuthors((list) => list.map((a, j) => (j === i ? value : a)))

  return (
    <form onSubmit={submit} aria-label={t.form} className="space-y-4">
      <div className="space-y-1.5">
        <Label htmlFor="ex-meta-title">{t.title}</Label>
        <Input
          id="ex-meta-title"
          value={title}
          maxLength={MAX_TITLE}
          onChange={(e) => setTitle(e.target.value)}
          aria-invalid={!!titleProblem}
          aria-describedby={titleProblem ? 'ex-meta-title-note' : undefined}
          disabled={disabled}
          autoFocus
        />
        {titleProblem && (
          <p id="ex-meta-title-note" className="text-[0.82rem] text-destructive">
            {titleProblem}
          </p>
        )}
      </div>
      <fieldset className="space-y-1.5">
        <legend className="mb-1.5 text-sm font-medium leading-none">{t.authors}</legend>
        {authors.map((author, i) => (
          <div key={i} className="flex items-center gap-2">
            <Input value={author} maxLength={MAX_AUTHOR} onChange={(e) => setAuthor(i, e.target.value)} aria-label={t.author(i + 1)} disabled={disabled} />
            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              aria-label={t.removeAuthor(i + 1)}
              onClick={() => setAuthors((list) => list.filter((_, j) => j !== i))}
              disabled={disabled}
            >
              <X />
            </Button>
          </div>
        ))}
        <Button
          type="button"
          variant="ghost"
          size="sm"
          onClick={() => setAuthors((list) => [...list, ''])}
          disabled={disabled || authors.length >= MAX_AUTHORS}
        >
          <Plus /> {t.addAuthor}
        </Button>
      </fieldset>
      <div className="flex gap-2">
        <Button type="submit" size="sm" disabled={disabled || !!titleProblem}>
          {saving && <Loader2 className="animate-spin" />} {tt.common.save}
        </Button>
        <Button type="button" size="sm" variant="ghost" onClick={onCancel} disabled={saving}>
          {tt.common.cancel}
        </Button>
      </div>
    </form>
  )
}
