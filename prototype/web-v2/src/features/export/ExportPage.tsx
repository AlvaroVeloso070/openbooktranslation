import { BookOpen, Check, ChevronLeft, Download, FileText, ImagePlus, Languages, TabletSmartphone } from 'lucide-react'
import { AnimatePresence, motion } from 'motion/react'
import { useEffect, useRef, useState } from 'react'
import { Link, useParams } from 'react-router'
import { toast } from 'sonner'
import type { ExportOut, OutputFormat, ProjectOut } from '@/api/types'
import { CoverArt } from '@/components/CoverArt'
import { Bar } from '@/components/Motion'
import { Toolbar } from '@/components/Toolbar'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Switch } from '@/components/ui/switch'
import { formatBytes, formatNumber, formatRelative, OUTPUT_FORMAT_LABEL, validOutputFormats } from '@/lib/format'
import { percent } from '@/lib/progress'
import { cn } from '@/lib/utils'
import { buildExport, useLibrary, useProject } from '@/stores/library'
import { useSettings, type Device } from '@/stores/settings'

const FORMAT_TEXT: Record<OutputFormat, { text: string; icon: typeof BookOpen }> = {
  epub: { text: 'For e-readers and reading apps.', icon: BookOpen },
  'bilingual-epub': { text: 'Each paragraph in both languages. Good for learning.', icon: Languages },
  docx: { text: 'To edit, share or print.', icon: FileText },
  md: { text: 'Plain text with headings and emphasis.', icon: FileText },
  txt: { text: 'Just the text.', icon: FileText },
}

const NO_EXPORTS: ExportOut[] = []

const DEVICES: { id: Device; name: string; text: string }[] = [
  { id: 'generic', name: 'Any reading app', text: 'Apple Books, Google Play Books, Calibre and most apps.' },
  { id: 'kindle', name: 'Kindle', text: 'Ready for Send to Kindle: fixed cover size and Kindle-style page numbers.' },
  { id: 'kobo', name: 'Kobo', text: 'Ready to copy over USB: cover and page numbers Kobo shows in the library.' },
]

export function ExportPage() {
  const { slug } = useParams()
  const p = useProject(slug)!
  const ereader = useSettings((s) => s.ereader)
  const formats = validOutputFormats(p.source_format)
  const [format, setFormat] = useState<OutputFormat>(formats[0])
  const [device, setDevice] = useState<Device>(ereader.device)
  const [pageNumbers, setPageNumbers] = useState(ereader.pageNumbers)
  const [charsPerPage, setCharsPerPage] = useState(ereader.charsPerPage)
  const [stage, setStage] = useState<{ label: string; value: number } | null>(null)
  const [result, setResult] = useState<ExportOut | null>(null)
  const history = useLibrary((s) => s.exports[p.slug] ?? NO_EXPORTS)
  const isEpub = format === 'epub' || format === 'bilingual-epub'
  const pct = percent(p.progress)

  const run = async () => {
    setResult(null)
    const steps = [
      'Collecting the translated chapters',
      isEpub ? 'Writing the EPUB' : `Writing the ${OUTPUT_FORMAT_LABEL[format]}`,
      ...(isEpub && device !== 'generic' ? ['Sizing the cover and adding page numbers'] : []),
      'Checking the file',
    ]
    for (let i = 0; i < steps.length; i++) {
      setStage({ label: steps[i], value: ((i + 0.5) / steps.length) * 100 })
      await new Promise((r) => setTimeout(r, 520 + Math.random() * 300))
    }
    setStage({ label: 'Done', value: 100 })
    await new Promise((r) => setTimeout(r, 200))
    const out = buildExport(p, format, device, pageNumbers && device !== 'generic', charsPerPage)
    useLibrary.getState().addExport(p.slug, out)
    setStage(null)
    setResult(out)
    toast('Exported', { description: out.name })
  }

  const action = isEpub && device !== 'generic' ? `Export for ${device === 'kindle' ? 'Kindle' : 'Kobo'}` : `Export ${OUTPUT_FORMAT_LABEL[format]}`

  return (
    <>
      <Toolbar
        title={
          <Link to={`/books/${p.slug}`} className="flex items-center gap-1 text-muted-foreground transition-colors hover:text-foreground">
            <ChevronLeft className="size-4" />
            <span className="font-normal">{p.title}</span>
          </Link>
        }
      />
      <div className="flex-1 overflow-y-auto">
        <div className="mx-auto max-w-[52rem] px-10 pb-28 pt-8">
          <h2 className="font-book text-[1.9rem] leading-tight tracking-[-0.01em]">Export</h2>
          <p className="mt-1 text-muted-foreground">
            {pct >= 100 ? 'The whole book is translated.' : `${Math.floor(pct)}% is translated. Paragraphs that are not translated yet keep the original text.`}
          </p>

          <Section title="Format">
            <div className="grid grid-cols-2 gap-2.5 md:grid-cols-3" role="radiogroup" aria-label="Format">
              {formats.map((f) => {
                const Icon = FORMAT_TEXT[f].icon
                return (
                  <Choice key={f} selected={format === f} onSelect={() => setFormat(f)}>
                    <Icon className="mb-2 size-4 text-muted-foreground" />
                    <p className="text-[0.92rem] font-medium">{OUTPUT_FORMAT_LABEL[f]}</p>
                    <p className="mt-0.5 text-[0.82rem] leading-relaxed text-muted-foreground">{FORMAT_TEXT[f].text}</p>
                  </Choice>
                )
              })}
            </div>
          </Section>

          <AnimatePresence initial={false}>
            {isEpub && (
              <motion.div
                initial={{ opacity: 0, height: 0 }}
                animate={{ opacity: 1, height: 'auto' }}
                exit={{ opacity: 0, height: 0 }}
                className="overflow-hidden"
              >
                <Section title="Reading on">
                  <div className="grid grid-cols-3 gap-2.5" role="radiogroup" aria-label="Reading on">
                    {DEVICES.map((d) => (
                      <Choice key={d.id} selected={device === d.id} onSelect={() => setDevice(d.id)}>
                        <TabletSmartphone className="mb-2 size-4 text-muted-foreground" />
                        <p className="text-[0.92rem] font-medium">{d.name}</p>
                        <p className="mt-0.5 text-[0.82rem] leading-relaxed text-muted-foreground">{d.text}</p>
                      </Choice>
                    ))}
                  </div>
                  <AnimatePresence initial={false}>
                    {device !== 'generic' && (
                      <motion.div
                        initial={{ opacity: 0, height: 0 }}
                        animate={{ opacity: 1, height: 'auto' }}
                        exit={{ opacity: 0, height: 0 }}
                        className="overflow-hidden"
                      >
                        <div className="mt-4 flex flex-wrap items-center gap-x-8 gap-y-3 rounded-lg bg-foreground/[0.03] px-4 py-3">
                          <div className="flex items-center gap-2.5">
                            <Switch id="ex-pages" checked={pageNumbers} onCheckedChange={setPageNumbers} />
                            <Label htmlFor="ex-pages">Add page numbers</Label>
                          </div>
                          <div className={cn('flex items-center gap-2.5 transition-opacity', !pageNumbers && 'pointer-events-none opacity-40')}>
                            <Label htmlFor="ex-cpp">Characters per page</Label>
                            <Input
                              id="ex-cpp"
                              type="number"
                              min={500}
                              max={10000}
                              step={50}
                              value={charsPerPage}
                              onChange={(e) => setCharsPerPage(Number(e.target.value))}
                              className="h-7 w-24 tabular"
                            />
                            <span className="text-[0.82rem] text-muted-foreground">1,850 matches Kindle</span>
                          </div>
                        </div>
                      </motion.div>
                    )}
                  </AnimatePresence>
                </Section>
              </motion.div>
            )}
          </AnimatePresence>

          {isEpub && <CoverSection p={p} />}

          <AnimatePresence>{result && <ResultCard key={result.modified_at} result={result} slug={p.slug} />}</AnimatePresence>

          {history.length > 0 && (
            <Section title="Earlier exports">
              <ul className="divide-y divide-border/70">
                {history.map((f) => (
                  <motion.li layout key={f.name + f.modified_at} className="flex items-center gap-3 py-2.5 text-[0.9rem]">
                    <FileText className="size-4 text-muted-foreground" />
                    <span className="min-w-0 flex-1 truncate">{f.name}</span>
                    <span className="text-[0.82rem] text-faint tabular">{formatBytes(f.size)}</span>
                    <span className="w-24 text-right text-[0.82rem] text-faint">{formatRelative(f.modified_at)}</span>
                    <Button variant="ghost" size="icon-sm" aria-label={`Download ${f.name}`} asChild>
                      <a href={f.url} download={f.name}>
                        <Download />
                      </a>
                    </Button>
                  </motion.li>
                ))}
              </ul>
            </Section>
          )}
        </div>
      </div>

      <div className="flex h-16 shrink-0 items-center gap-4 border-t border-border/70 bg-background/85 px-10 backdrop-blur">
        <div className="min-w-0 flex-1">
          <AnimatePresence mode="wait">
            {stage ? (
              <motion.div key="stage" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} className="space-y-1.5">
                <p className="text-[0.85rem] text-muted-foreground">{stage.label}…</p>
                <Bar value={stage.value} active />
              </motion.div>
            ) : (
              <motion.p
                key="summary"
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                exit={{ opacity: 0 }}
                className="truncate text-[0.85rem] text-muted-foreground"
              >
                {OUTPUT_FORMAT_LABEL[format]}
                {isEpub && device !== 'generic' ? ` for ${device === 'kindle' ? 'Kindle' : 'Kobo'}` : ''}, {formatNumber(p.progress.total)} paragraphs
              </motion.p>
            )}
          </AnimatePresence>
        </div>
        <Button size="lg" className="min-w-44" disabled={!!stage} onClick={run}>
          <Download /> {action}
        </Button>
      </div>
    </>
  )
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="mt-9">
      <h3 className="mb-3 text-[0.95rem] font-semibold">{title}</h3>
      {children}
    </section>
  )
}

function Choice({ selected, onSelect, children }: { selected: boolean; onSelect: () => void; children: React.ReactNode }) {
  return (
    <button
      type="button"
      role="radio"
      aria-checked={selected}
      onClick={onSelect}
      className={cn(
        'relative rounded-xl border p-3.5 text-left transition-[background-color,border-color] duration-200',
        selected ? 'border-primary/55 bg-tint' : 'border-border bg-card/40 hover:bg-foreground/[0.03]',
      )}
    >
      <AnimatePresence>
        {selected && (
          <motion.span
            initial={{ scale: 0.4, opacity: 0 }}
            animate={{ scale: 1, opacity: 1 }}
            exit={{ scale: 0.4, opacity: 0 }}
            transition={{ type: 'spring', stiffness: 500, damping: 30 }}
            className="absolute right-3 top-3 grid size-4 place-items-center rounded-full bg-primary text-primary-foreground"
          >
            <Check className="size-2.5" strokeWidth={3} />
          </motion.span>
        )}
      </AnimatePresence>
      {children}
    </button>
  )
}

function CoverSection({ p }: { p: ProjectOut }) {
  const input = useRef<HTMLInputElement>(null)
  const [over, setOver] = useState(false)
  const custom = p.cover_url?.startsWith('blob:')
  const original = useRef(p.cover_url && !custom ? p.cover_url : null)

  useEffect(() => {
    if (p.cover_url && !p.cover_url.startsWith('blob:')) original.current = p.cover_url
  }, [p.cover_url])

  const take = (file: File | undefined) => {
    if (!file) return
    if (!/^image\/(jpeg|png|webp|gif)$/.test(file.type)) {
      toast.error('That file is not a cover image', { description: 'Use a JPEG, PNG, WebP or GIF.' })
      return
    }
    useLibrary.getState().setCover(p.slug, URL.createObjectURL(file))
    toast('Cover replaced', { description: 'Exports from now on use it.' })
  }

  return (
    <Section title="Cover">
      <div
        onDragOver={(e) => {
          e.preventDefault()
          e.stopPropagation()
          setOver(true)
        }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => {
          e.preventDefault()
          e.stopPropagation()
          setOver(false)
          take(e.dataTransfer.files[0])
        }}
        className={cn('flex items-center gap-6 rounded-xl border border-dashed p-4 transition-colors', over ? 'border-primary bg-tint' : 'border-border')}
      >
        <motion.div
          key={p.cover_url ?? 'generated'}
          initial={{ opacity: 0, scale: 0.94 }}
          animate={{ opacity: 1, scale: 1 }}
          transition={{ type: 'spring', stiffness: 260, damping: 26 }}
        >
          <CoverArt slug={p.slug} title={p.title} author={p.authors[0]} url={p.cover_url} className="w-20" />
        </motion.div>
        <div className="min-w-0 flex-1">
          <p className="text-[0.92rem]">
            {custom ? 'Your image' : p.cover_url ? 'The book’s own cover' : 'No cover in the book. A title page cover is generated.'}
          </p>
          <p className="mt-0.5 text-[0.82rem] text-muted-foreground">Drop an image here to replace it. JPEG, PNG, WebP or GIF, up to 20 MB.</p>
          <div className="mt-3 flex gap-2">
            <Button size="sm" variant="outline" onClick={() => input.current?.click()}>
              <ImagePlus /> Choose image…
            </Button>
            {custom && (
              <Button size="sm" variant="ghost" onClick={() => useLibrary.getState().setCover(p.slug, original.current)}>
                Use the book’s cover
              </Button>
            )}
          </div>
          <input ref={input} type="file" accept="image/jpeg,image/png,image/webp,image/gif" hidden onChange={(e) => take(e.target.files?.[0])} />
        </div>
      </div>
    </Section>
  )
}

function ResultCard({ result, slug }: { result: ExportOut; slug: string }) {
  return (
    <motion.section
      initial={{ opacity: 0, y: 12, scale: 0.98 }}
      animate={{ opacity: 1, y: 0, scale: 1 }}
      exit={{ opacity: 0 }}
      transition={{ type: 'spring', stiffness: 260, damping: 28 }}
      className="mt-9 rounded-xl border border-ok/25 bg-ok/[0.06] p-5"
      aria-live="polite"
    >
      <div className="flex items-start gap-4">
        <span className="mt-0.5 grid size-6 shrink-0 place-items-center rounded-full bg-ok/20 text-ok">
          <Check className="size-3.5" strokeWidth={2.5} />
        </span>
        <div className="min-w-0 flex-1">
          <p className="truncate font-medium">{result.name}</p>
          <dl className="mt-2 flex flex-wrap gap-x-7 gap-y-1 text-[0.85rem]">
            <Fact term="Size">{formatBytes(result.size)}</Fact>
            {result.pages !== null && <Fact term="Pages">{formatNumber(result.pages)}</Fact>}
            <Fact term="Translated">
              {formatNumber(result.translated + result.edited)} of {formatNumber(result.total)}
            </Fact>
            {result.cover && <Fact term="Cover">{result.cover === 'custom' ? 'Your image' : result.cover === 'found' ? 'From the book' : 'Generated'}</Fact>}
          </dl>
          {result.warnings.length > 0 && (
            <ul className="mt-3 space-y-1 text-[0.85rem] text-warn">
              {result.warnings.map((w) => (
                <li key={w}>{w}</li>
              ))}
            </ul>
          )}
        </div>
        <div className="flex shrink-0 gap-2">
          {slug === 'fables-retold' && (
            <Button size="sm" variant="outline" asChild>
              <Link to={`/books/${slug}/preview`}>Preview</Link>
            </Button>
          )}
          <Button size="sm" asChild>
            <a href={result.url} download={result.name}>
              <Download /> Download
            </a>
          </Button>
        </div>
      </div>
    </motion.section>
  )
}

function Fact({ term, children }: { term: string; children: React.ReactNode }) {
  return (
    <div className="flex gap-1.5">
      <dt className="text-muted-foreground">{term}</dt>
      <dd>{children}</dd>
    </div>
  )
}
