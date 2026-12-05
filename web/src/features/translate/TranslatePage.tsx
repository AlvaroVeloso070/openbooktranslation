/**
 * The Translate screen (`/books/:slug`): the book, its engine, model and effort, the run controls,
 * live progress from the job's event stream (overall and per chapter, time left, speed, tokens and
 * cost), the quality stages, failed paragraphs with Retry, the activity feed, and the banners for
 * rate limits (with auto-resume) and sign-in. "Book settings" opens the inspector sheet.
 */
import { Loader2, Pause, Play, SlidersHorizontal, Square } from 'lucide-react'
import { AnimatePresence } from 'motion/react'
import { useEffect, useState, type ReactNode } from 'react'
import { toast } from 'sonner'
import { CoverArt } from '@/components/CoverArt'
import { AnimatedNumber, Bar } from '@/components/Motion'
import { Segmented } from '@/components/Segmented'
import { Toolbar } from '@/components/Toolbar'
import { Button } from '@/components/ui/button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { BookSettingsSheet } from '@/features/book/BookSettingsSheet'
import { useBook } from '@/features/book/useBook'
import type { PipelineConfig, ProjectOut } from '@/lib/api/types'
import { formatRemaining } from '@/lib/eta'
import { BOOK_FORMAT_LABEL, formatClock, formatCompact, formatDate, formatNumber, langName } from '@/lib/format'
import { loadAutoResume, saveAutoResume } from '@/lib/run'
import { useNow } from '@/lib/useNow'
import { useEngines } from '@/stores/engines'
import { useServer } from '@/stores/server'
import { useUi } from '@/stores/ui'
import { ActivityFeed, FailedList, QualitySummary } from './ActivityFeed'
import { ChapterList } from './ChapterList'
import { EngineModelSelect } from './EngineModelSelect'
import { AuthNotice, DoneNotice, FailedNotice, Notice, RateLimitNotice } from './Notices'
import { costText, percentOf, percentText, phaseText, runPhase } from './runView'
import { usePipeline } from './usePipeline'
import { useTranslateRun, type TranslateRun } from './useTranslateRun'

type Effort = PipelineConfig['engine']['effort']

const EFFORTS: { value: Effort; label: string }[] = [
  { value: 'low', label: 'Low' },
  { value: 'medium', label: 'Medium' },
  { value: 'high', label: 'High' },
]

export function TranslatePage() {
  const { book, reload } = useBook()
  // A fresh screen (stream, feed, estimate) for every book.
  return <TranslateScreen key={book.slug} book={book} reload={reload} />
}

function TranslateScreen({ book, reload }: { book: ProjectOut; reload: () => Promise<ProjectOut | null> }) {
  const [inspector, setInspector] = useState(false)
  const run = useTranslateRun(book, reload)
  const pipeline = usePipeline(book.slug)

  return (
    <>
      <Toolbar title="Translate" subtitle={book.title}>
        <Button variant="ghost" size="sm" onClick={() => setInspector(true)}>
          <SlidersHorizontal /> Book settings
        </Button>
      </Toolbar>
      <div className="flex-1 overflow-y-auto">
        <div className="mx-auto max-w-[68rem] px-10 pt-8 pb-20">
          <Header book={book} run={run} pipeline={pipeline} reload={reload} />
          <ProgressPanel book={book} run={run} />
          <div className="mt-10 grid grid-cols-1 gap-10 lg:grid-cols-[minmax(0,1fr)_20rem]">
            <ChapterList book={book} running={run.state.running} />
            <div className="space-y-8 lg:sticky lg:top-4 lg:self-start">
              <QualitySummary book={book} stages={run.state.stages} revised={run.state.revised} />
              <FailedList book={book} failures={run.failures} retrying={run.retrying} busy={run.busy} onRetry={(g) => void run.retry(g)} />
              <ActivityFeed book={book} items={run.feed} />
            </div>
          </div>
        </div>
      </div>
      <BookSettingsSheet
        book={book}
        open={inspector}
        onOpenChange={setInspector}
        jobRunning={run.busy}
        onSaved={(config) => {
          pipeline.setConfig(config)
          void reload()
        }}
      />
    </>
  )
}

function Header({
  book,
  run,
  pipeline,
  reload,
}: {
  book: ProjectOut
  run: TranslateRun
  pipeline: ReturnType<typeof usePipeline>
  reload: () => Promise<unknown>
}) {
  const engines = useEngines((s) => s.engines)
  const config = pipeline.config
  const engineId = config?.engine.id ?? book.engine.id
  const engine = engines.find((e) => e.id === engineId)
  const supportsEffort = engine?.capabilities.supports_effort ?? true
  const status = run.job?.status ?? null
  const locked = status === 'running' || !config || pipeline.saving
  const pct = percentOf(run.overall)

  return (
    <div className="grid grid-cols-[8.5rem_minmax(0,1fr)] gap-8">
      <CoverArt slug={book.slug} title={book.title} author={book.authors[0]} url={book.cover_url} layoutId={`cover-${book.slug}`} className="w-[8.5rem]" />
      <div className="flex min-w-0 flex-col">
        <h2 className="font-book text-[2.1rem] leading-[1.1] tracking-[-0.015em] text-foreground/95">{book.title}</h2>
        {book.authors.length > 0 && <p className="mt-1.5 text-[1.02rem] text-muted-foreground">{book.authors.join(', ')}</p>}
        <dl className="mt-4 flex flex-wrap gap-x-8 gap-y-2 text-[0.88rem]">
          <Fact term="Languages">
            {langName(book.source_language)} → {langName(book.target_language)}
          </Fact>
          <Fact term="Book">
            {BOOK_FORMAT_LABEL[book.source_format]}
            {book.chapters > 0 && `, ${book.chapters} ${book.chapters === 1 ? 'chapter' : 'chapters'}`}
          </Fact>
          <Fact term="Added">{formatDate(book.created_at)}</Fact>
        </dl>
        <div className="mt-auto flex flex-wrap items-center gap-2 pt-5">
          <EngineModelSelect
            engine={engineId}
            model={config?.engine.model ?? book.engine.model}
            disabled={locked}
            onChange={async (id, model) => {
              const stored = await pipeline.saveEngine({ id, model })
              if (!stored) return
              await reload()
              const name = engines.find((e) => e.id === id)?.display_name ?? id
              toast(id === engineId ? `Using ${model} for this book` : `Using ${name} for this book`)
            }}
          />
          <Tooltip>
            <TooltipTrigger asChild>
              <span>
                <Segmented
                  size="md"
                  aria-label="Effort"
                  value={config?.engine.effort ?? 'medium'}
                  disabled={!supportsEffort || locked}
                  onValueChange={(effort) => void pipeline.saveEngine({ effort })}
                  items={EFFORTS}
                />
              </span>
            </TooltipTrigger>
            <TooltipContent>
              {supportsEffort
                ? 'How long the model thinks before translating. Higher is slower and more careful.'
                : `${engine?.display_name ?? 'This engine'} has no effort setting.`}
            </TooltipContent>
          </Tooltip>
          <Controls run={run} pct={pct} />
        </div>
      </div>
    </div>
  )
}

function Controls({ run, pct }: { run: TranslateRun; pct: number }) {
  const status = run.job?.status ?? null
  const { controls, pending } = run
  const active = status === 'running' || status === 'paused'
  const spin = (action: string) => (pending === action ? <Loader2 className="animate-spin" /> : null)
  return (
    <div className="ml-auto flex items-center gap-2">
      {active && (
        <Tooltip>
          <TooltipTrigger asChild>
            <Button variant="ghost" disabled={!controls.cancel} onClick={run.cancel}>
              {spin('cancel') ?? <Square className="size-3.5" />} Stop
            </Button>
          </TooltipTrigger>
          <TooltipContent>Stop the translation. Finished paragraphs are kept.</TooltipContent>
        </Tooltip>
      )}
      {status === 'running' ? (
        <Button variant="secondary" className="min-w-28" disabled={!controls.pause} onClick={run.pause}>
          {spin('pause') ?? <Pause />} Pause
        </Button>
      ) : status === 'paused' ? (
        <Button className="min-w-28" disabled={!controls.resume} onClick={run.resume}>
          {spin('resume') ?? <Play />} Resume
        </Button>
      ) : run.remaining > 0 || run.overall.total === 0 ? (
        <Button className="min-w-36" disabled={!controls.start} onClick={() => void run.start()}>
          {spin('start') ?? <Play />} {pct > 0 ? 'Continue translation' : 'Start translation'}
        </Button>
      ) : null}
    </div>
  )
}

function Fact({ term, children }: { term: string; children: ReactNode }) {
  return (
    <div className="flex gap-2">
      <dt className="text-faint">{term}</dt>
      <dd className="text-foreground/80">{children}</dd>
    </div>
  )
}

function ProgressPanel({ book, run }: { book: ProjectOut; run: TranslateRun }) {
  const now = useNow(1000)
  const override = useServer((s) => s.health?.engine_override ?? null)
  const engines = useEngines((s) => s.engines)
  const engine = engines.find((e) => e.id === book.engine.id)
  const [autoResume, setAutoResume] = useState(() => loadAutoResume(book.slug))
  const { state, overall, eta } = run
  const pct = percentOf(overall)
  const phase = runPhase(run.job, state.running, state.pause, overall, run.remaining)
  const running = phase === 'running'
  const paused = phase === 'paused' || phase === 'rate_limited' || phase === 'auth_required'
  const usage = book.usage
  const reconnecting = !state.closed && !state.connected && state.reconnects > 0

  useEffect(() => {
    // Engines (and their capabilities) for the cost line and the effort control.
    void useEngines.getState().load()
  }, [])

  return (
    <section className="mt-10" aria-label="Progress">
      <AnimatePresence initial={false}>
        {phase === 'rate_limited' && (
          <RateLimitNotice
            key="rate"
            resumeAfter={state.pause?.resumeAfter ?? run.job?.resume_after ?? null}
            message={state.pause?.message ?? null}
            autoResume={autoResume}
            onAutoResume={(on) => {
              setAutoResume(on)
              saveAutoResume(book.slug, on)
            }}
            onResume={run.resume}
            busy={run.pending !== null}
          />
        )}
        {phase === 'auth_required' && (
          <AuthNotice
            key="auth"
            message={state.pause?.message ?? null}
            hint={state.pause?.hint ?? engine?.setup_hint ?? 'Sign in to the engine, then resume.'}
            onResume={run.resume}
            onSettings={() => useUi.getState().openSettings('engines', book.engine.id)}
            busy={run.pending !== null}
          />
        )}
        {phase === 'paused' && (
          <Notice key="paused" tone="info" label="Paused">
            <p>Paused. Nothing is sent to the engine until you resume, and settings you change now apply when you resume.</p>
          </Notice>
        )}
        {phase === 'job_failed' && (
          <Notice key="failed-job" tone="danger" label="Run failed" title="The run stopped because of an error">
            <p className="text-[0.88rem] text-muted-foreground">{run.job?.reason ?? 'Unknown error.'} Continue to pick up where it stopped.</p>
          </Notice>
        )}
        {phase === 'interrupted' && (
          <Notice key="interrupted" tone="info" label="Interrupted">
            <p>The last run was interrupted when the server stopped. Continue to pick up where it stopped.</p>
          </Notice>
        )}
        {!running && !paused && phase !== 'starting' && book.progress.failed > 0 && (
          <FailedNotice key="failed" slug={book.slug} failed={book.progress.failed} onRetry={() => void run.start()} disabled={!run.controls.start} />
        )}
        {phase === 'done' && book.progress.failed === 0 && <DoneNotice key="done" slug={book.slug} />}
      </AnimatePresence>

      <div className="flex items-end justify-between gap-6">
        <div className="flex items-baseline gap-5">
          <span className="sr-only">{percentText(overall)} translated</span>
          <AnimatedNumber
            value={pct}
            format={(n) => `${n >= 100 ? 100 : Math.floor(n)}%`}
            className="font-book text-[3.4rem] leading-none font-light tracking-[-0.03em] text-foreground/90"
          />
          <div className="pb-1">
            <p className="text-[0.95rem] text-foreground/85" data-testid="run-status">
              {phaseText(phase, book, overall.failed)}
            </p>
            <p className="text-[0.88rem] text-muted-foreground" data-testid="run-count">
              {formatNumber(overall.done)} of {formatNumber(overall.total)} paragraphs
            </p>
          </div>
        </div>
        {(running || paused) && (
          <div className="pb-1 text-right" data-testid="time-left">
            <p className="text-[0.95rem] text-foreground/85">{paused ? 'Paused' : formatRemaining(eta.remainingMs)}</p>
            <p className="text-[0.88rem] text-muted-foreground">
              {paused
                ? 'Time left is measured again when it resumes'
                : eta.remainingMs !== null
                  ? `Done around ${formatClock(now + eta.remainingMs)}`
                  : 'Measuring the speed over the first chunks'}
            </p>
          </div>
        )}
      </div>

      <div role="progressbar" aria-label="Book translated" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.floor(pct)} className="mt-5">
        <Bar value={pct} active={running} className="h-1.5" />
      </div>

      <dl className="mt-5 grid grid-cols-2 gap-4 text-[0.85rem] md:grid-cols-4">
        <Stat term="Speed">{running && run.paragraphsPerMinute !== null ? `${formatNumber(run.paragraphsPerMinute)} paragraphs a minute` : '—'}</Stat>
        <Stat term="Sent">
          <AnimatedNumber value={usage.input_tokens + usage.cache_read_tokens + usage.cache_write_tokens} format={(n) => formatCompact(Math.round(n))} /> tokens
        </Stat>
        <Stat term="Received">
          <AnimatedNumber value={usage.output_tokens} format={(n) => formatCompact(Math.round(n))} /> tokens
        </Stat>
        <Stat term="Cost">{costText(usage, engine)}</Stat>
      </dl>

      {(override || reconnecting) && (
        <p className="mt-4 text-[0.82rem] text-muted-foreground" role="status">
          {reconnecting
            ? 'Reconnecting to the live updates…'
            : 'Demo mode: this server runs every job on the fake engine, which marks the text with the target language.'}
        </p>
      )}
    </section>
  )
}

function Stat({ term, children }: { term: string; children: ReactNode }) {
  return (
    <div className="border-l border-border pl-3">
      <dt className="text-faint">{term}</dt>
      <dd className="mt-0.5 text-foreground/85">{children}</dd>
    </div>
  )
}
