/**
 * The import sheet: opens for a book file dropped anywhere or picked with "Add book", asks for
 * the target language, the source language and the preset, then uploads it
 * (`POST /api/projects`) with a progress bar. Errors stay in the sheet with the server's message
 * and hint (e.g. a PDF without the `pdf` extra). A PDF also gets a note that complex layouts are
 * still in development.
 *
 * The target language starts from the settings' `default_target_language`, else the last one
 * used, else the browser's; the preset from `default_preset`, else Quick.
 */
import { AlertCircle, AlertTriangle, FileText } from 'lucide-react'
import { AnimatePresence, motion } from 'motion/react'
import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router'
import { toast } from 'sonner'
import { bookPath } from '@/app/routes'
import { isBookFile } from '@/app/shortcuts'
import { LanguageSelect } from '@/components/LanguageSelect'
import { Bar } from '@/components/Motion'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Label } from '@/components/ui/label'
import { AddonInstall } from '@/features/system/AddonInstall'
import { isAddon } from '@/features/system/addons'
import { getT, useT } from '@/i18n'
import { ApiError, api } from '@/lib/api/client'
import { importBook } from '@/lib/api/upload'
import { formatBytes } from '@/lib/format'
import { defaultTargetLanguage, isLanguageTag } from '@/lib/languages'
import { cn } from '@/lib/utils'
import { FALLBACK_PRESET, useAppSettings } from '@/stores/appSettings'
import { useLibrary } from '@/stores/library'
import { useUi } from '@/stores/ui'

/** The built-in presets (described in `t.library.import.presets`); other presets show their name. */
const DEFAULT_PRESETS = ['fast', 'quality']

/** The last target language chosen, remembered for the next import when the settings name none. */
const TARGET_KEY = 'obt.import.targetLanguage'

function savedTarget(): string {
  try {
    const saved = localStorage.getItem(TARGET_KEY)
    if (saved && isLanguageTag(saved)) return saved
  } catch {
    // Storage unavailable: fall back to the browser's language.
  }
  return defaultTargetLanguage()
}

export function ImportSheet() {
  const file = useUi((s) => s.importFile)
  // A fresh form for every file, so nothing carries over from the last import.
  return (
    <Dialog open={!!file} onOpenChange={(open) => !open && useUi.getState().set({ importFile: null })}>
      {file && <ImportForm key={`${file.name}-${file.size}-${file.lastModified}`} file={file} />}
    </Dialog>
  )
}

function ImportForm({ file }: { file: File }) {
  const navigate = useNavigate()
  const t = useT()
  const m = t.library.import
  // Until the user picks, the language and the preset follow the app settings
  // (`default_target_language`, `default_preset`), which may arrive after the sheet opens.
  const settings = useAppSettings((s) => s.settings)
  const [lastTarget] = useState(savedTarget)
  const [picked, setTarget] = useState<string | null>(null)
  const [source, setSource] = useState('auto')
  const [presets, setPresets] = useState<string[]>(DEFAULT_PRESETS)
  const [pickedPreset, setPreset] = useState<string | null>(null)
  const settingsTarget = settings?.default_target_language
  const target = picked ?? (settingsTarget && isLanguageTag(settingsTarget) ? settingsTarget : lastTarget)
  const settingsPreset = settings?.default_preset
  const preset = pickedPreset ?? (settingsPreset && presets.includes(settingsPreset) ? settingsPreset : FALLBACK_PRESET)
  const [progress, setProgress] = useState<number | null>(null)
  const [error, setError] = useState<ApiError | null>(null)
  const abort = useRef<AbortController | null>(null)
  const uploading = progress !== null
  const isPdf = file.name.toLowerCase().endsWith('.pdf')
  const unknownType = !isBookFile(file.name)

  useEffect(() => {
    let live = true
    void useAppSettings.getState().load()
    api.presets({ toast: false }).then(
      (list) => live && list.length > 0 && setPresets(list.map((p) => p.name)),
      () => undefined, // keep the built-in names
    )
    return () => {
      live = false
      abort.current?.abort()
    }
  }, [])

  const close = () => useUi.getState().set({ importFile: null })

  const add = async () => {
    setError(null)
    setProgress(0)
    abort.current = new AbortController()
    try {
      const project = await importBook(
        file,
        { target_language: target, source_language: source === 'auto' ? null : source, preset },
        { toast: false, onProgress: setProgress, signal: abort.current.signal },
      )
      try {
        localStorage.setItem(TARGET_KEY, target)
      } catch {
        // Not remembered; nothing else depends on it.
      }
      useLibrary.getState().upsert(project)
      close()
      const done = getT().library.import
      toast(done.added, { description: done.addedText })
      navigate(bookPath(project.slug))
    } catch (e) {
      if (abort.current?.signal.aborted) return // the sheet went away
      setError(e instanceof ApiError ? e : new ApiError(0, { code: 'error', message: String(e) }))
      setProgress(null)
    }
  }

  const uploaded = progress !== null && progress >= 1
  const stage = !uploading ? null : uploaded ? (isPdf ? m.convertingPdf : m.reading) : m.uploading

  return (
    <DialogContent
      className="sm:max-w-md"
      onInteractOutside={(e) => uploading && e.preventDefault()}
      onEscapeKeyDown={(e) => uploading && e.preventDefault()}
      showCloseButton={!uploading}
    >
      <DialogHeader>
        <DialogTitle>{m.title}</DialogTitle>
        <DialogDescription>{m.description}</DialogDescription>
      </DialogHeader>
      <div className="space-y-5">
        <div className="flex items-center gap-3 rounded-lg bg-foreground/[0.04] px-3 py-2.5">
          <FileText className="size-5 shrink-0 text-muted-foreground" />
          <div className="min-w-0">
            <p className="truncate text-sm" title={file.name}>
              {file.name}
            </p>
            <p className="text-xs text-muted-foreground">{formatBytes(file.size)}</p>
          </div>
        </div>
        {unknownType && <p className="text-[0.82rem] text-warn">{m.notABook}</p>}
        {isPdf && (
          <div role="status" className="flex gap-2.5 rounded-lg border border-warn/30 bg-warn/8 px-3 py-2.5 text-[0.82rem] leading-relaxed">
            <AlertTriangle className="mt-0.5 size-4 shrink-0 text-warn" />
            <p className="min-w-0">{m.pdfInDevelopment}</p>
          </div>
        )}
        <div className="flex items-center justify-between gap-4">
          <Label htmlFor="import-target">{m.translateInto}</Label>
          <LanguageSelect id="import-target" value={target} onChange={setTarget} />
        </div>
        <div className="flex items-center justify-between gap-4">
          <Label htmlFor="import-source">{m.writtenIn}</Label>
          <LanguageSelect id="import-source" value={source} onChange={setSource} allowAuto />
        </div>
        <div className="space-y-2">
          <Label id="import-preset">{m.howTo}</Label>
          <div className="grid grid-cols-2 gap-2" role="radiogroup" aria-labelledby="import-preset">
            {presets.map((id) => {
              const known = m.presets[id]
              return (
                <button
                  key={id}
                  type="button"
                  role="radio"
                  aria-checked={preset === id}
                  disabled={uploading}
                  onClick={() => setPreset(id)}
                  className={cn(
                    'rounded-lg border p-3 text-left outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring',
                    preset === id ? 'border-primary/60 bg-tint' : 'border-border hover:bg-foreground/[0.03]',
                  )}
                >
                  <p className="text-sm font-medium">{known?.name ?? id}</p>
                  {known && <p className="mt-1 text-xs leading-relaxed text-muted-foreground">{known.text}</p>}
                </button>
              )
            })}
          </div>
          <p className="text-xs text-muted-foreground">{m.changeLater}</p>
        </div>
        <AnimatePresence>
          {uploading && (
            <motion.div initial={{ opacity: 0, height: 0 }} animate={{ opacity: 1, height: 'auto' }} className="space-y-1.5 overflow-hidden">
              <div role="progressbar" aria-label={m.upload} aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round((progress ?? 0) * 100)}>
                <Bar value={(progress ?? 0) * 100} active />
              </div>
              <p className="text-xs text-muted-foreground">{stage}…</p>
            </motion.div>
          )}
        </AnimatePresence>
        {error && (
          <div role="alert" className="flex gap-2.5 rounded-lg border border-destructive/30 bg-destructive/8 px-3 py-2.5 text-[0.85rem]">
            <AlertCircle className="mt-0.5 size-4 shrink-0 text-destructive" />
            <div className="min-w-0">
              <p>{error.message}</p>
              {error.code === 'missing_extra' && isAddon(error.addon) ? (
                <AddonInstall name={error.addon} />
              ) : (
                error.hint && <p className="mt-1 text-[0.78rem] text-muted-foreground">{error.hint}</p>
              )}
            </div>
          </div>
        )}
      </div>
      <DialogFooter>
        <Button variant="ghost" disabled={uploading} onClick={close}>
          {t.common.cancel}
        </Button>
        <Button disabled={uploading || !isLanguageTag(target)} onClick={add}>
          {error ? t.common.retry : m.addToLibrary}
        </Button>
      </DialogFooter>
    </DialogContent>
  )
}
