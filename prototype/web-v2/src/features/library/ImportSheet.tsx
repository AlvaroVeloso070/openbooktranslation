import { FileText } from 'lucide-react'
import { AnimatePresence, motion } from 'motion/react'
import { useState } from 'react'
import { useNavigate } from 'react-router'
import { toast } from 'sonner'
import { LanguageSelect } from '@/components/LanguageSelect'
import { Bar } from '@/components/Motion'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Label } from '@/components/ui/label'
import { formatBytes } from '@/lib/format'
import { cn } from '@/lib/utils'
import { useLibrary } from '@/stores/library'
import { useSettings } from '@/stores/settings'
import { useUi } from '@/stores/ui'

const PRESETS = [
  { id: 'quality', name: 'Careful', text: 'Reads the book first for names and style, then checks every chapter. Slower.' },
  { id: 'fast', name: 'Quick', text: 'Translates straight through with the basic checks. About twice as fast.' },
] as const

export function ImportSheet() {
  const file = useUi((s) => s.importFile)
  const set = useUi((s) => s.set)
  // A fresh form for every file, so nothing carries over from the last import.
  return (
    <Dialog open={!!file} onOpenChange={(o) => !o && set({ importFile: null })}>
      {file && <ImportForm key={`${file.name}-${file.size}`} file={file} />}
    </Dialog>
  )
}

function ImportForm({ file }: { file: { name: string; size: number } }) {
  const set = useUi((s) => s.set)
  const defaults = useSettings((s) => s.defaults)
  const [target, setTarget] = useState(defaults.targetLanguage)
  const [preset, setPreset] = useState<'quality' | 'fast'>(defaults.preset)
  const [stage, setStage] = useState<null | { label: string; value: number }>(null)
  const navigate = useNavigate()

  const isPdf = file.name.toLowerCase().endsWith('.pdf')

  const add = async () => {
    const steps = isPdf
      ? ['Uploading', 'Converting the PDF (large books take a few minutes)', 'Finding chapters']
      : ['Uploading', 'Reading the book', 'Finding chapters']
    for (let i = 0; i < steps.length; i++) {
      setStage({ label: steps[i], value: ((i + 0.3) / steps.length) * 100 })
      await new Promise((r) => setTimeout(r, isPdf && i === 1 ? 1400 : 650))
    }
    setStage({ label: 'Done', value: 100 })
    await new Promise((r) => setTimeout(r, 250))
    const slug = useLibrary.getState().importBook(file.name, target)
    set({ importFile: null })
    toast('Added to your library', { description: 'Check the settings, then start the translation.' })
    navigate(`/books/${slug}`)
  }

  return (
    <DialogContent className="sm:max-w-md" onInteractOutside={(e) => stage && e.preventDefault()} onEscapeKeyDown={(e) => stage && e.preventDefault()}>
      <DialogHeader>
        <DialogTitle>Add a book</DialogTitle>
        <DialogDescription>The book stays on this computer. Only the text being translated is sent to the engine you choose.</DialogDescription>
      </DialogHeader>
      <div className="space-y-5">
        <div className="flex items-center gap-3 rounded-lg bg-foreground/[0.04] px-3 py-2.5">
          <FileText className="size-5 text-muted-foreground" />
          <div className="min-w-0">
            <p className="truncate text-sm">{file.name}</p>
            <p className="text-xs text-muted-foreground">{formatBytes(file.size)}</p>
          </div>
        </div>
        <div className="flex items-center justify-between gap-4">
          <Label htmlFor="import-target">Translate into</Label>
          <LanguageSelect id="import-target" value={target} onChange={setTarget} />
        </div>
        <div className="space-y-2">
          <Label>How to translate</Label>
          <div className="grid grid-cols-2 gap-2" role="radiogroup">
            {PRESETS.map((p) => (
              <button
                key={p.id}
                type="button"
                role="radio"
                aria-checked={preset === p.id}
                onClick={() => setPreset(p.id)}
                className={cn(
                  'rounded-lg border p-3 text-left transition-colors',
                  preset === p.id ? 'border-primary/60 bg-tint' : 'border-border hover:bg-foreground/[0.03]',
                )}
              >
                <p className="text-sm font-medium">{p.name}</p>
                <p className="mt-1 text-xs leading-relaxed text-muted-foreground">{p.text}</p>
              </button>
            ))}
          </div>
        </div>
        <AnimatePresence>
          {stage && (
            <motion.div initial={{ opacity: 0, height: 0 }} animate={{ opacity: 1, height: 'auto' }} className="space-y-1.5 overflow-hidden">
              <Bar value={stage.value} active={stage.value < 100} />
              <p className="text-xs text-muted-foreground">{stage.label}…</p>
            </motion.div>
          )}
        </AnimatePresence>
      </div>
      <DialogFooter>
        <Button variant="ghost" disabled={!!stage} onClick={() => set({ importFile: null })}>
          Cancel
        </Button>
        <Button disabled={!!stage} onClick={add}>
          Add to library
        </Button>
      </DialogFooter>
    </DialogContent>
  )
}
