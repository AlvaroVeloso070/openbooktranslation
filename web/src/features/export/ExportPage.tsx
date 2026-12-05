/**
 * Export (`/books/:slug/export`): check the title and authors the exports are named after (E16),
 * pick a format the source allows, the device the EPUB is for or the PDF's page size, and the
 * cover; build the book (`POST .../exports`) with staged progress; read the report; and download
 * or open earlier exports.
 *
 * The device fills the book's `output.ereader` (E11), which the export reads from `pipeline.yaml`:
 * "Any reading app" turns the e-reader pass off; Kindle and Kobo turn it on, with the page-number
 * options. The two devices get the same EPUB today, so which of them was chosen is remembered in
 * this browser only, for the labels.
 *
 * The PDF's page size and table of contents fill the book's `output.pdf` (E16) the same way; the
 * e-reader pass does not apply to a PDF, so the device choice is hidden for it.
 *
 * "Open in reader" links to `/books/:slug/preview?export=<file name>` for the files the reader
 * can show (`fileKind`). A PDF opens instead in a new tab, at the URL the server serves it
 * inline from, and a Word document has no open link. File names carry the book's title, so they
 * may have spaces and any letter: the link encodes the name, and the download links use the URLs
 * the server gives (already encoded).
 */
import {
  AlertTriangle,
  BookOpen,
  Check,
  ChevronLeft,
  Download,
  ExternalLink,
  FileText,
  ImagePlus,
  Languages,
  Loader2,
  Printer,
  RectangleVertical,
  TabletSmartphone,
} from 'lucide-react'
import { AnimatePresence, motion } from 'motion/react'
import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { Link } from 'react-router'
import { toast } from 'sonner'
import { bookPath } from '@/app/routes'
import { CoverArt } from '@/components/CoverArt'
import { Bar } from '@/components/Motion'
import { Toolbar } from '@/components/Toolbar'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Switch } from '@/components/ui/switch'
import { useBook } from '@/features/book/useBook'
import { api } from '@/lib/api/client'
import { fileKind } from '@/features/preview/files'
import type { ExportFileOut, ExportOut, OutputFormat, PdfConfig, PdfPageSize, PipelineConfig, ProjectOut } from '@/lib/api/types'
import { formatBytes, formatNumber, formatRelative, OUTPUT_FORMAT_LABEL, PDF_PAGE_SIZE_LABEL, validOutputFormats } from '@/lib/format'
import { numberProblem } from '@/lib/pipelineDefaults'
import { percent } from '@/lib/progress'
import { cn } from '@/lib/utils'
import { DEVICE_NAME, deviceOf, ereaderFor, rememberDevice, savedDevice, type Device } from './ereader'
import { TitleSection } from './TitleSection'

const FORMAT_TEXT: Record<OutputFormat, { text: string; icon: typeof BookOpen }> = {
  epub: { text: 'For e-readers and reading apps.', icon: BookOpen },
  'bilingual-epub': { text: 'Each paragraph in both languages. Good for learning.', icon: Languages },
  docx: { text: 'To edit, share or print.', icon: FileText },
  md: { text: 'Plain text with headings and emphasis.', icon: FileText },
  txt: { text: 'Just the text.', icon: FileText },
  pdf: { text: 'To print, or to read on any screen.', icon: Printer },
}

const DEVICES: { id: Device; name: string; text: string }[] = [
  { id: 'generic', name: 'Any reading app', text: 'Apple Books, Google Play Books, Calibre and most apps. The book is left as it is.' },
  { id: 'kindle', name: 'Kindle', text: 'Ready for Send to Kindle: a cover that fills the screen and Kindle-style page numbers.' },
  { id: 'kobo', name: 'Kobo', text: 'Ready to copy over USB: the cover and page numbers Kobo shows in the library.' },
]

const PAGE_SIZES: { id: PdfPageSize; text: string }[] = [
  { id: 'a5', text: '148 × 210 mm, a paperback page. Easy to read on a tablet.' },
  { id: 'a4', text: '210 × 297 mm, the usual printer paper outside North America.' },
  { id: 'us-letter', text: '8.5 × 11 in, the usual printer paper in North America.' },
  { id: '6x9in', text: 'A common size for printed books.' },
]

const CPP_BOUNDS = { min: 500, max: 10_000 }
const COVER_TYPES = /^image\/(jpeg|png|webp|gif)$/

const isEpub = (f: OutputFormat) => f === 'epub' || f === 'bilingual-epub'
const downloadUrl = (url: string) => `${url}${url.includes('?') ? '&' : '?'}download=1`
/** The reader on an export (E13-7 reads `?export=`), for the files it can show: not PDFs or Word documents. */
const readerUrl = (slug: string, name: string) => (fileKind(name) ? `${bookPath(slug, 'preview')}?export=${encodeURIComponent(name)}` : null)
/** PDFs open in the browser's own viewer, in a new tab. */
const isPdf = (name: string) => /\.pdf$/i.test(name)

type Stage = { label: string; step: number; steps: number }

export function ExportPage() {
  const { book, reload } = useBook()
  const formats: OutputFormat[] = book.output_formats.length > 0 ? book.output_formats : validOutputFormats(book.source_format)
  const [config, setConfig] = useState<PipelineConfig | null>(null)
  const [configFailed, setConfigFailed] = useState(false)
  const [picked, setPicked] = useState<OutputFormat | null>(null)
  const [device, setDevice] = useState<Device>(savedDevice)
  const [pageNumbers, setPageNumbers] = useState(true)
  const [charsPerPage, setCharsPerPage] = useState('1850')
  const [pageSize, setPageSize] = useState<PdfPageSize>('a5')
  const [toc, setToc] = useState(true)
  const [stage, setStage] = useState<Stage | null>(null)
  const [result, setResult] = useState<ExportOut | null>(null)
  const [history, setHistory] = useState<ExportFileOut[] | null>(null)
  const pct = percent(book.progress)
  // The format picked here, else the book's (`output.format`), else the first the source allows.
  const format = picked && formats.includes(picked) ? picked : config && formats.includes(config.output.format) ? config.output.format : formats[0]
  const epub = isEpub(format)
  const pdf = format === 'pdf'
  const cppProblem = epub && device !== 'generic' && pageNumbers ? numberProblem(charsPerPage, null, CPP_BOUNDS) : null

  const loadHistory = useCallback(async () => {
    try {
      setHistory(await api.exports(book.slug, { toast: false }))
    } catch {
      setHistory((h) => h ?? [])
    }
  }, [book.slug])

  useEffect(() => {
    let live = true
    api.pipeline(book.slug, { toast: false }).then(
      (c) => {
        if (!live) return
        setConfig(c)
        const e = c.output.ereader
        setDevice(deviceOf(e))
        setPageNumbers(e.page_numbers !== 'off')
        setCharsPerPage(String(e.chars_per_page))
        setPageSize(c.output.pdf.page_size)
        setToc(c.output.pdf.toc)
      },
      () => live && setConfigFailed(true),
    )
    api.exports(book.slug, { toast: false }).then(
      (files) => live && setHistory(files),
      () => live && setHistory([]),
    )
    return () => {
      live = false
    }
  }, [book.slug])

  const run = async () => {
    if (cppProblem) return
    setResult(null)
    // The book's settings this format reads: the e-reader pass for an EPUB, the page for a PDF.
    const ereader = config && epub ? ereaderFor(device, config.output.ereader, pageNumbers, Number(charsPerPage)) : null
    const pdfOptions: PdfConfig | null = config && pdf ? { ...config.output.pdf, page_size: pageSize, toc } : null
    const output = !config
      ? null
      : ereader && JSON.stringify(ereader) !== JSON.stringify(config.output.ereader)
        ? { ...config.output, ereader }
        : pdfOptions && JSON.stringify(pdfOptions) !== JSON.stringify(config.output.pdf)
          ? { ...config.output, pdf: pdfOptions }
          : null
    const labels = [
      ...(output ? [pdf || device === 'generic' ? 'Saving the export settings' : `Preparing for ${DEVICE_NAME[device]}`] : []),
      epub ? 'Writing the EPUB' : pdf ? 'Laying out the pages' : `Writing the ${OUTPUT_FORMAT_LABEL[format]}`,
      'Checking the file',
    ]
    let step = 0
    const next = () => setStage({ label: labels[step], step: step++, steps: labels.length })
    try {
      if (output && config) {
        next()
        setConfig(await api.savePipeline(book.slug, { ...config, output }))
      }
      rememberDevice(device)
      next()
      const out = await api.buildExport(book.slug, format)
      next()
      await loadHistory()
      setResult(out)
      toast('Exported', { description: out.name })
    } catch {
      // The toast already says what went wrong.
    } finally {
      setStage(null)
    }
  }

  const action = epub && device !== 'generic' ? `Export for ${DEVICE_NAME[device]}` : `Export ${OUTPUT_FORMAT_LABEL[format]}`
  const remaining = book.progress.total - book.progress.done - book.progress.edited

  return (
    <div className="flex h-full min-h-0 flex-col">
      <Toolbar
        title={
          <Link to={bookPath(book.slug)} className="flex items-center gap-1 text-muted-foreground transition-colors hover:text-foreground">
            <ChevronLeft className="size-4" />
            <span className="font-normal">{book.title}</span>
          </Link>
        }
      />
      <div className="flex-1 overflow-y-auto">
        <div className="mx-auto max-w-[52rem] px-10 pb-28 pt-8">
          <h2 className="font-book text-[1.9rem] leading-tight tracking-[-0.01em]">Export</h2>
          <p className="mt-1 text-muted-foreground">
            {remaining <= 0
              ? 'The whole book is translated.'
              : `${Math.floor(pct)}% is translated. ${formatNumber(remaining)} paragraphs that are not translated yet keep the original text.`}
          </p>
          {configFailed && (
            <p className="mt-3 flex items-center gap-2 text-[0.85rem] text-warn">
              <AlertTriangle className="size-4" /> The book’s settings could not be read, so the export uses them as they are.
            </p>
          )}

          <TitleSection book={book} reload={reload} format={format} busy={!!stage} />

          <Section title="Format">
            <div className="grid grid-cols-2 gap-2.5 md:grid-cols-3" role="radiogroup" aria-label="Format">
              {formats.map((f) => {
                const Icon = FORMAT_TEXT[f].icon
                return (
                  <Choice key={f} selected={format === f} onSelect={() => setPicked(f)} disabled={!!stage}>
                    <Icon className="mb-2 size-4 text-muted-foreground" />
                    <p className="text-[0.92rem] font-medium">{OUTPUT_FORMAT_LABEL[f]}</p>
                    <p className="mt-0.5 text-[0.82rem] leading-relaxed text-muted-foreground">{FORMAT_TEXT[f].text}</p>
                  </Choice>
                )
              })}
            </div>
          </Section>

          <AnimatePresence initial={false}>
            {epub && (
              <motion.div
                initial={{ opacity: 0, height: 0 }}
                animate={{ opacity: 1, height: 'auto' }}
                exit={{ opacity: 0, height: 0 }}
                className="overflow-hidden"
              >
                <Section title="Reading on">
                  <div className="grid grid-cols-3 gap-2.5" role="radiogroup" aria-label="Reading on">
                    {DEVICES.map((d) => (
                      <Choice key={d.id} selected={device === d.id} onSelect={() => setDevice(d.id)} disabled={!!stage || !config}>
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
                            <Switch id="ex-pages" checked={pageNumbers} onCheckedChange={setPageNumbers} disabled={!!stage || !config} />
                            <Label htmlFor="ex-pages">Add page numbers</Label>
                          </div>
                          <div className={cn('flex items-center gap-2.5 transition-opacity', !pageNumbers && 'pointer-events-none opacity-40')}>
                            <Label htmlFor="ex-cpp">Characters per page</Label>
                            <Input
                              id="ex-cpp"
                              type="number"
                              inputMode="numeric"
                              min={CPP_BOUNDS.min}
                              max={CPP_BOUNDS.max}
                              step={50}
                              value={charsPerPage}
                              disabled={!pageNumbers || !!stage || !config}
                              aria-invalid={!!cppProblem}
                              aria-describedby="ex-cpp-note"
                              onChange={(e) => setCharsPerPage(e.target.value)}
                              className="h-7 w-24 tabular"
                            />
                            <span id="ex-cpp-note" className={cn('text-[0.82rem]', cppProblem ? 'text-destructive' : 'text-muted-foreground')}>
                              {cppProblem ?? '1,850 matches Kindle'}
                            </span>
                          </div>
                        </div>
                      </motion.div>
                    )}
                  </AnimatePresence>
                </Section>
              </motion.div>
            )}
          </AnimatePresence>

          <AnimatePresence initial={false}>
            {pdf && (
              <motion.div
                initial={{ opacity: 0, height: 0 }}
                animate={{ opacity: 1, height: 'auto' }}
                exit={{ opacity: 0, height: 0 }}
                className="overflow-hidden"
              >
                <Section title="Page size">
                  <div className="grid grid-cols-2 gap-2.5 md:grid-cols-4" role="radiogroup" aria-label="Page size">
                    {PAGE_SIZES.map((p) => (
                      <Choice key={p.id} selected={pageSize === p.id} onSelect={() => setPageSize(p.id)} disabled={!!stage || !config}>
                        <RectangleVertical className="mb-2 size-4 text-muted-foreground" />
                        <p className="text-[0.92rem] font-medium">{PDF_PAGE_SIZE_LABEL[p.id]}</p>
                        <p className="mt-0.5 text-[0.82rem] leading-relaxed text-muted-foreground">{p.text}</p>
                      </Choice>
                    ))}
                  </div>
                  <div className="mt-4 flex flex-wrap items-center gap-x-2.5 gap-y-1 rounded-lg bg-foreground/[0.03] px-4 py-3">
                    <Switch id="ex-toc" checked={toc} onCheckedChange={setToc} disabled={!!stage || !config} />
                    <Label htmlFor="ex-toc">Add a table of contents</Label>
                    <span className="text-[0.82rem] text-muted-foreground">After the title page, with the page of each chapter.</span>
                  </div>
                </Section>
              </motion.div>
            )}
          </AnimatePresence>

          {(epub || pdf) && <CoverSection book={book} reload={reload} busy={!!stage} pdf={pdf} />}

          <AnimatePresence>{result && <ResultCard key={result.modified_at + result.name} result={result} slug={book.slug} />}</AnimatePresence>

          <Section title="Earlier exports">
            {history === null ? (
              <Loader2 className="size-4 animate-spin text-muted-foreground" aria-label="Loading the exports" />
            ) : history.length === 0 ? (
              <p className="text-[0.88rem] text-muted-foreground">Nothing exported yet.</p>
            ) : (
              <ul className="divide-y divide-border/70" aria-label="Earlier exports">
                {history.map((f) => {
                  const reader = readerUrl(book.slug, f.name)
                  return (
                    <motion.li layout key={f.name} className="flex items-center gap-3 py-2.5 text-[0.9rem]">
                      <FileText className="size-4 text-muted-foreground" />
                      <span className="min-w-0 flex-1 truncate">{f.name}</span>
                      <span className="text-[0.82rem] text-faint tabular">{formatBytes(f.size)}</span>
                      <span className="w-24 text-right text-[0.82rem] text-faint">{formatRelative(f.modified_at)}</span>
                      {reader ? (
                        <Button variant="ghost" size="sm" asChild>
                          <Link to={reader} aria-label={`Open ${f.name} in the reader`}>
                            <BookOpen /> Open
                          </Link>
                        </Button>
                      ) : isPdf(f.name) ? (
                        <Button variant="ghost" size="sm" asChild>
                          <a href={f.url} target="_blank" rel="noopener noreferrer" aria-label={`Open ${f.name} in a new tab`}>
                            <ExternalLink /> Open
                          </a>
                        </Button>
                      ) : (
                        <span className="w-[4.4rem]" />
                      )}
                      <Button variant="ghost" size="icon-sm" aria-label={`Download ${f.name}`} asChild>
                        <a href={downloadUrl(f.url)} download={f.name}>
                          <Download />
                        </a>
                      </Button>
                    </motion.li>
                  )
                })}
              </ul>
            )}
          </Section>
        </div>
      </div>

      <div className="flex h-16 shrink-0 items-center gap-4 border-t border-border/70 bg-background/85 px-10 backdrop-blur">
        <div className="min-w-0 flex-1">
          <AnimatePresence mode="wait">
            {stage ? (
              <motion.div
                key="stage"
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                exit={{ opacity: 0 }}
                className="space-y-1.5"
                role="progressbar"
                aria-label="Export"
                aria-valuemin={0}
                aria-valuemax={stage.steps}
                aria-valuenow={stage.step}
                aria-valuetext={stage.label}
              >
                <p className="text-[0.85rem] text-muted-foreground">
                  {stage.label}… <span className="text-faint">{`${stage.step + 1} of ${stage.steps}`}</span>
                </p>
                <Bar value={((stage.step + 0.5) / stage.steps) * 100} active />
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
                {epub && device !== 'generic' ? ` for ${DEVICE_NAME[device]}` : ''}
                {pdf ? `, ${PDF_PAGE_SIZE_LABEL[pageSize]}` : ''}, {formatNumber(book.progress.total)} paragraphs
              </motion.p>
            )}
          </AnimatePresence>
        </div>
        <Button size="lg" className="min-w-44" disabled={!!stage || !!cppProblem} onClick={() => void run()}>
          {stage ? <Loader2 className="animate-spin" /> : <Download />} {action}
        </Button>
      </div>
    </div>
  )
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="mt-9">
      <h3 className="mb-3 text-[0.95rem] font-semibold">{title}</h3>
      {children}
    </section>
  )
}

function Choice({ selected, onSelect, disabled, children }: { selected: boolean; onSelect: () => void; disabled?: boolean; children: ReactNode }) {
  return (
    <button
      type="button"
      role="radio"
      aria-checked={selected}
      onClick={onSelect}
      disabled={disabled}
      className={cn(
        'relative rounded-xl border p-3.5 text-left outline-none transition-[background-color,border-color] duration-200 focus-visible:ring-2 focus-visible:ring-ring disabled:cursor-default',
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

function CoverSection({ book, reload, busy, pdf }: { book: ProjectOut; reload: () => Promise<ProjectOut | null>; busy: boolean; pdf: boolean }) {
  const input = useRef<HTMLInputElement>(null)
  const [over, setOver] = useState(false)
  const [working, setWorking] = useState(false)
  const custom = book.cover === 'custom'

  const take = async (file: File | undefined) => {
    if (!file) return
    if (!COVER_TYPES.test(file.type)) {
      toast.error('That file is not a cover image', { description: 'Use a JPEG, PNG, WebP or GIF.' })
      return
    }
    setWorking(true)
    try {
      await api.uploadCover(book.slug, file)
      await reload()
      toast('Cover replaced', { description: 'Exports from now on use it.' })
    } catch {
      // The toast says why (too large, not an image).
    } finally {
      setWorking(false)
    }
  }

  const remove = async () => {
    setWorking(true)
    try {
      await api.deleteCover(book.slug)
      await reload()
      toast('Your image was removed', { description: 'Exports use the book’s own cover again, if it has one.' })
    } catch {
      // The toast says why.
    } finally {
      setWorking(false)
    }
  }

  const disabled = busy || working

  return (
    <Section title="Cover">
      <div
        data-testid="cover-drop"
        onDragOver={(e) => {
          if (!e.dataTransfer.types.includes('Files')) return
          e.preventDefault()
          setOver(true)
        }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => {
          // Prevented, so the window-wide import ignores it.
          e.preventDefault()
          setOver(false)
          if (!disabled) void take(e.dataTransfer.files[0])
        }}
        className={cn('flex items-center gap-6 rounded-xl border border-dashed p-4 transition-colors', over ? 'border-primary bg-tint' : 'border-border')}
      >
        <motion.div
          key={book.cover_url ?? 'generated'}
          initial={{ opacity: 0, scale: 0.94 }}
          animate={{ opacity: 1, scale: 1 }}
          transition={{ type: 'spring', stiffness: 260, damping: 26 }}
          className="relative"
        >
          <CoverArt slug={book.slug} title={book.title} author={book.authors[0]} url={book.cover_url} className="w-20" />
          {working && (
            <div className="absolute inset-0 grid place-items-center rounded-[3px_6px_6px_3px] bg-background/60">
              <Loader2 className="size-4 animate-spin" aria-label="Saving the cover" />
            </div>
          )}
        </motion.div>
        <div className="min-w-0 flex-1">
          <p className="text-[0.92rem]" data-testid="cover-label">
            {custom
              ? 'Your image'
              : book.cover === 'found'
                ? 'The book’s own cover'
                : pdf
                  ? 'The book has no cover. The PDF starts with its title page.'
                  : 'The book has no cover. E-readers show its title instead.'}
          </p>
          <p className="mt-0.5 text-[0.82rem] text-muted-foreground">Drop an image here to replace it. JPEG, PNG, WebP or GIF, up to 20 MB.</p>
          <div className="mt-3 flex gap-2">
            <Button size="sm" variant="outline" onClick={() => input.current?.click()} disabled={disabled}>
              <ImagePlus /> Choose image…
            </Button>
            {custom && (
              <Button size="sm" variant="ghost" onClick={() => void remove()} disabled={disabled}>
                Remove your image
              </Button>
            )}
          </div>
          <input
            ref={input}
            type="file"
            accept="image/jpeg,image/png,image/webp,image/gif"
            hidden
            aria-label="Cover image"
            onChange={(e) => {
              const file = e.target.files?.[0]
              e.target.value = ''
              void take(file)
            }}
          />
        </div>
      </div>
    </Section>
  )
}

const COVER_TEXT: Record<string, string> = { custom: 'Your image', found: 'From the book', none: 'None' }

function ResultCard({ result, slug }: { result: ExportOut; slug: string }) {
  const reader = readerUrl(slug, result.name)
  return (
    <motion.section
      initial={{ opacity: 0, y: 12, scale: 0.98 }}
      animate={{ opacity: 1, y: 0, scale: 1 }}
      exit={{ opacity: 0 }}
      transition={{ type: 'spring', stiffness: 260, damping: 28 }}
      className="mt-9 rounded-xl border border-ok/25 bg-ok/[0.06] p-5"
      aria-live="polite"
      aria-label="Export report"
    >
      <div className="flex items-start gap-4">
        <span className="mt-0.5 grid size-6 shrink-0 place-items-center rounded-full bg-ok/20 text-ok">
          <Check className="size-3.5" strokeWidth={2.5} />
        </span>
        <div className="min-w-0 flex-1">
          <p className="truncate font-medium">{result.name}</p>
          <dl className="mt-2 flex flex-wrap gap-x-7 gap-y-1 text-[0.85rem]">
            <Fact term="Size">{formatBytes(result.size)}</Fact>
            {result.pages != null && <Fact term="Pages">{formatNumber(result.pages)}</Fact>}
            <Fact term="Translated">
              {formatNumber(result.translated)} of {formatNumber(result.total)}
            </Fact>
            {result.edited > 0 && <Fact term="Edited by you">{formatNumber(result.edited)}</Fact>}
            {result.cover != null && <Fact term="Cover">{COVER_TEXT[result.cover] ?? result.cover}</Fact>}
          </dl>
          {(result.warnings.length > 0 || result.invalid.length > 0 || result.untranslated > 0) && (
            <ul className="mt-3 space-y-1 text-[0.85rem] text-warn">
              {result.untranslated > 0 && (
                <li>
                  {formatNumber(result.untranslated)} paragraphs keep the original text
                  {result.failed > 0 ? ` (${formatNumber(result.failed)} failed; retry them on the Translate screen)` : ''}.
                </li>
              )}
              {result.invalid.length > 0 && (
                <li>{formatNumber(result.invalid.length)} paragraphs broke the formatting and kept the original text. Fix them in Review.</li>
              )}
              {result.warnings.map((w) => (
                <li key={w}>{w}</li>
              ))}
            </ul>
          )}
        </div>
        <div className="flex shrink-0 gap-2">
          {reader && (
            <Button size="sm" variant="outline" asChild>
              <Link to={reader}>Open in reader</Link>
            </Button>
          )}
          {isPdf(result.name) && (
            <Button size="sm" variant="outline" asChild>
              <a href={result.url} target="_blank" rel="noopener noreferrer" aria-label="Open the PDF in a new tab">
                <ExternalLink /> Open
              </a>
            </Button>
          )}
          <Button size="sm" asChild>
            <a href={downloadUrl(result.url)} download={result.name}>
              <Download /> Download
            </a>
          </Button>
        </div>
      </div>
    </motion.section>
  )
}

function Fact({ term, children }: { term: string; children: ReactNode }) {
  return (
    <div className="flex gap-1.5">
      <dt className="text-muted-foreground">{term}</dt>
      <dd>{children}</dd>
    </div>
  )
}
