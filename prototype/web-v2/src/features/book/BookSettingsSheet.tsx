/**
 * Per-book settings in an inspector panel. They start from the defaults in Settings and override
 * them for this book only (backend: the project's `pipeline.yaml` and `glossary.yaml`).
 */
import { Plus, X } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'
import type { EngineId, ProjectOut } from '@/api/types'
import { EngineModelSelect } from '@/components/EngineModelSelect'
import { LanguageSelect } from '@/components/LanguageSelect'
import { Button } from '@/components/ui/button'
import { Label } from '@/components/ui/label'
import { Sheet, SheetContent, SheetDescription, SheetFooter, SheetHeader, SheetTitle } from '@/components/ui/sheet'
import { Slider } from '@/components/ui/slider'
import { Textarea } from '@/components/ui/textarea'
import { useLibrary } from '@/stores/library'

const GLOSSARY: Record<string, [string, string][]> = {
  'pride-and-prejudice': [
    ['Mr. Darcy', 'Sr. Darcy'],
    ['Longbourn', 'Longbourn'],
    ['Netherfield Park', 'Netherfield Park'],
    ['entailed', 'vinculada por morgadio'],
  ],
}

export function BookSettingsSheet({ p, open, onOpenChange }: { p: ProjectOut; open: boolean; onOpenChange: (o: boolean) => void }) {
  const [from, setFrom] = useState(p.source_language ?? 'auto')
  const [to, setTo] = useState(p.target_language)
  const [engine, setEngine] = useState<{ id: EngineId; model: string }>({ id: p.engine.id, model: p.engine.model })
  const [concurrency, setConcurrency] = useState(p.engine.concurrency)
  const [style, setStyle] = useState('')
  const [glossary, setGlossary] = useState<[string, string][]>(GLOSSARY[p.slug] ?? [])

  const save = () => {
    const lib = useLibrary.getState()
    lib.setLanguages(p.slug, from, to)
    lib.setEngine(p.slug, { ...engine, concurrency })
    onOpenChange(false)
    toast('Book settings saved', { description: 'Chunks that start from now on use them.' })
  }

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent className="w-[26rem] gap-0 sm:max-w-[26rem]">
        <SheetHeader className="border-b border-border">
          <SheetTitle>Book settings</SheetTitle>
          <SheetDescription>These apply to “{p.title}” only. Defaults for new books are in Settings.</SheetDescription>
        </SheetHeader>
        <div className="flex-1 space-y-6 overflow-y-auto p-4">
          <Row label="Translate from" htmlFor="bs-from">
            <LanguageSelect id="bs-from" value={from} onChange={setFrom} allowAuto />
          </Row>
          <Row label="Translate into" htmlFor="bs-to">
            <LanguageSelect id="bs-to" value={to} onChange={setTo} />
          </Row>
          <div className="space-y-2">
            <Label htmlFor="bs-engine">Engine and model</Label>
            <EngineModelSelect id="bs-engine" className="w-full" engine={engine.id} model={engine.model} onChange={(id, model) => setEngine({ id, model })} />
          </div>
          <div className="space-y-3">
            <div className="flex items-baseline justify-between">
              <Label>Parallel requests</Label>
              <span className="text-sm text-muted-foreground tabular">{concurrency}</span>
            </div>
            <Slider min={1} max={16} step={1} value={[concurrency]} onValueChange={([v]) => setConcurrency(v)} />
            <p className="text-xs text-muted-foreground">More is faster but reaches rate limits sooner.</p>
          </div>
          <div className="space-y-2">
            <Label htmlFor="bs-style">Style instructions</Label>
            <Textarea
              id="bs-style"
              value={style}
              onChange={(e) => setStyle(e.target.value)}
              rows={4}
              placeholder="For example: keep the period feel, use “você” in dialogue, keep British titles such as Mr. and Mrs."
            />
          </div>
          <div className="space-y-2">
            <div className="flex items-baseline justify-between">
              <Label>Glossary</Label>
              <Button variant="ghost" size="xs" onClick={() => setGlossary((g) => [...g, ['', '']])}>
                <Plus /> Add term
              </Button>
            </div>
            {glossary.length === 0 ? (
              <p className="text-xs text-muted-foreground">Names and terms that must always be translated the same way. The analysis step fills this in.</p>
            ) : (
              <div className="divide-y divide-border rounded-lg border border-border">
                {glossary.map(([src, dst], i) => (
                  <div key={i} className="group grid grid-cols-[1fr_1fr_1.5rem] items-center">
                    <input
                      aria-label="Term"
                      value={src}
                      onChange={(e) => setGlossary((g) => g.map((x, j) => (j === i ? [e.target.value, x[1]] : x)))}
                      className="h-8 min-w-0 bg-transparent px-2.5 text-sm outline-none"
                    />
                    <input
                      aria-label="Translation"
                      value={dst}
                      onChange={(e) => setGlossary((g) => g.map((x, j) => (j === i ? [x[0], e.target.value] : x)))}
                      className="h-8 min-w-0 border-l border-border bg-transparent px-2.5 text-sm outline-none"
                    />
                    <button
                      type="button"
                      aria-label="Remove term"
                      onClick={() => setGlossary((g) => g.filter((_, j) => j !== i))}
                      className="grid place-items-center text-faint opacity-0 transition-opacity group-hover:opacity-100 focus-visible:opacity-100"
                    >
                      <X className="size-3.5" />
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
        <SheetFooter className="flex-row justify-end border-t border-border">
          <Button variant="ghost" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button onClick={save}>Save</Button>
        </SheetFooter>
      </SheetContent>
    </Sheet>
  )
}

function Row({ label, htmlFor, children }: { label: string; htmlFor: string; children: React.ReactNode }) {
  return (
    <div className="flex items-center justify-between gap-4">
      <Label htmlFor={htmlFor}>{label}</Label>
      {children}
    </div>
  )
}
