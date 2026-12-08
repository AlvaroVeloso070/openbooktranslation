/**
 * The Translate screen (`/books/:slug`): the book, its engine, model and effort, the run controls,
 * live progress from the job's event stream (overall and per chapter, time left, speed, tokens and
 * cost), the quality stages, failed paragraphs with Retry, the activity feed, and the banners for
 * rate limits (with auto-resume) and sign-in. The "Glossary and style" card runs the analysis
 * and opens its sheet (style notes, glossary); "Book settings" opens the inspector sheet.
 */
import { Loader2, Pause, Play, SlidersHorizontal, Sparkles, Square } from 'lucide-react'
import { AnimatePresence } from 'motion/react'
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { toast } from 'sonner'
import { CoverArt } from '@/components/CoverArt'
import { AnimatedNumber, Bar } from '@/components/Motion'
import { Segmented } from '@/components/Segmented'
import { Toolbar } from '@/components/Toolbar'
import { Button } from '@/components/ui/button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { BookSettingsSheet } from '@/features/book/BookSettingsSheet'
import { GlossarySheet } from '@/features/book/GlossarySheet'
import { useAnalysis } from '@/features/book/useAnalysis'
import { useBook } from '@/features/book/useBook'
import { useGlossary } from '@/features/book/useGlossary'
import { getT, useT } from '@/i18n'
import { api } from '@/lib/api/client'
import type { PipelineConfig, ProjectOut } from '@/lib/api/types'
import { originalAuthors, originalTitle, shownAuthors, shownTitle } from '@/lib/bookTitle'
import { formatDuration, formatRemaining } from '@/lib/eta'
import { BOOK_FORMAT_LABEL, formatClock, formatCompact, formatDate, formatNumber, langName } from '@/lib/format'
import { loadAutoResume, saveAutoResume } from '@/lib/run'
import { useNow } from '@/lib/useNow'
import { useEngines } from '@/stores/engines'
import { useServer } from '@/stores/server'
import { useUi } from '@/stores/ui'
import { ActivityFeed, FailedList, QualitySummary } from './ActivityFeed'
import { AnalysisCard } from './AnalysisCard'
import { ChapterList } from './ChapterList'
import { EngineModelSelect } from './EngineModelSelect'
import { AuthNotice, DoneNotice, FailedNotice, Notice, RateLimitNotice } from './Notices'
import { costText, percentOf, percentText, phaseText, runPhase, stageTimes } from './runView'
import { usePipeline } from './usePipeline'
import { useTranslateRun, type TranslateRun } from './useTranslateRun'

type Effort = PipelineConfig['engine']['effort']

const EFFORTS: Effort[] = ['low', 'medium', 'high']

export function TranslatePage() {
  const { book, reload } = useBook()
  // A fresh screen (stream, feed, estimate) for every book.
  return <TranslateScreen key={book.slug} book={book} reload={reload} />
}

function TranslateScreen({ book, reload }: { book: ProjectOut; reload: () => Promise<ProjectOut | null> }) {
  const [inspector, setInspector] = useState(false)
  const [glossaryOpen, setGlossaryOpen] = useState(false)
  const pipeline = usePipeline(book.slug)
  const glossary = useGlossary(book.slug)
  const tt = useT()
  const t = tt.translate

  /** After the analysis or a save in the Glossary and style sheet: the glossary, style notes and `analyzed_at`. */
  const refresh = async () => {
    const [config] = await Promise.all([api.pipeline(book.slug, { toast: false }).catch(() => null), glossary.reload(), reload()])
    if (config) pipeline.setConfig(config)
  }
  const analysis = useAnalysis(book, refresh)
  const run = useTranslateRun(book, reload, analysis.running)

  // A run that starts with the analysis changes the glossary and the style notes too.
  const analyzeStage = run.state.stages.analyze?.status
  const latestRefresh = useRef(refresh)
  useEffect(() => {
    latestRefresh.current = refresh
  })
  useEffect(() => {
    if (analyzeStage === 'completed') void latestRefresh.current()
  }, [analyzeStage])
  // A run that starts by asking for the title (when the import got none) renames the book.
  const titleSaved = run.state.stages.metadata?.status === 'completed' && run.state.stages.metadata.data.saved === true
  const latestReload = useRef(reload)
  useEffect(() => {
    latestReload.current = reload
  })
  useEffect(() => {
    if (titleSaved) void latestReload.current()
  }, [titleSaved])

  return (
    <>
      <Toolbar title={t.title} subtitle={shownTitle(book)}>
        <Button variant="ghost" size="sm" onClick={() => setGlossaryOpen(true)}>
          <Sparkles /> {tt.book.analysis.title}
        </Button>
        <Button variant="ghost" size="sm" onClick={() => setInspector(true)}>
          <SlidersHorizontal /> {t.bookSettings}
        </Button>
      </Toolbar>
      <div className="flex-1 overflow-y-auto">
        <div className="mx-auto max-w-[68rem] px-10 pt-8 pb-20">
          <Header book={book} run={run} pipeline={pipeline} reload={reload} />
          <AnalysisCard
            book={book}
            entries={glossary.entries}
            config={pipeline.config}
            analysis={analysis}
            jobRunning={run.jobRunning}
            onEdit={() => setGlossaryOpen(true)}
          />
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
        onSaved={(config) => {
          pipeline.setConfig(config)
          void reload()
        }}
      />
      <GlossarySheet
        book={book}
        open={glossaryOpen}
        onOpenChange={setGlossaryOpen}
        analysis={analysis}
        jobRunning={run.jobRunning}
        onSaved={() => void refresh()}
      />
    </>
  )
}

/** The title and authors in the target language, with the originals in parentheses when they differ. */
function BookTitle({ book }: { book: ProjectOut }) {
  const original = originalTitle(book)
  const authors = shownAuthors(book)
  const originals = originalAuthors(book)
  const lang = book.book_language ?? book.source_language ?? undefined
  return (
    <>
      <h2 className="font-book text-[2.1rem] leading-[1.1] tracking-[-0.015em] text-foreground/95">
        {shownTitle(book)}
        {original && (
          <span lang={lang} className="mt-1.5 block text-[1.05rem] leading-snug tracking-normal text-faint" data-testid="original-title">
            ({original})
          </span>
        )}
      </h2>
      {authors.length > 0 && (
        <p className="mt-1.5 text-[1.02rem] text-muted-foreground">
          {authors.join(', ')}
          {originals && (
            <span lang={lang} className="ml-1.5 text-[0.88rem] text-faint" data-testid="original-authors">
              ({originals.join(', ')})
            </span>
          )}
        </p>
      )}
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
  // Also re-renders the language names and the date in the current language.
  const t = useT().translate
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
      <CoverArt
        slug={book.slug}
        title={shownTitle(book)}
        author={shownAuthors(book)[0]}
        url={book.cover_url}
        layoutId={`cover-${book.slug}`}
        className="w-[8.5rem]"
      />
      <div className="flex min-w-0 flex-col">
        <BookTitle book={book} />
        <dl className="mt-4 flex flex-wrap gap-x-8 gap-y-2 text-[0.88rem]">
          <Fact term={t.facts.languages}>
            {langName(book.source_language)} → {langName(book.target_language)}
          </Fact>
          <Fact term={t.facts.book}>
            {BOOK_FORMAT_LABEL[book.source_format]}
            {book.chapters > 0 && `, ${t.chapters(book.chapters)}`}
          </Fact>
          <Fact term={t.facts.added}>{formatDate(book.created_at)}</Fact>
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
              toast(getT().translate.usingForBook(id === engineId ? model : name))
            }}
          />
          <Tooltip>
            <TooltipTrigger asChild>
              <span>
                <Segmented
                  size="md"
                  aria-label={t.effort}
                  value={config?.engine.effort ?? 'medium'}
                  disabled={!supportsEffort || locked}
                  onValueChange={(effort) => void pipeline.saveEngine({ effort })}
                  items={EFFORTS.map((value) => ({ value, label: t.efforts[value] }))}
                />
              </span>
            </TooltipTrigger>
            <TooltipContent>{supportsEffort ? t.effortHint : t.noEffort(engine?.display_name ?? t.thisEngine)}</TooltipContent>
          </Tooltip>
          <Controls run={run} pct={pct} />
        </div>
      </div>
    </div>
  )
}

function Controls({ run, pct }: { run: TranslateRun; pct: number }) {
  const t = useT().translate
  const status = run.job?.status ?? null
  const { controls, pending } = run
  const active = status === 'running' || status === 'paused'
  const spin = (action: string) => (pending === action ? <Loader2 className="animate-spin" /> : null)
  // While the analysis runs, the button that is off says why.
  const waits = (button: ReactNode) =>
    run.analyzing ? (
      <Tooltip>
        <TooltipTrigger asChild>
          <span>{button}</span>
        </TooltipTrigger>
        <TooltipContent>{t.waitsForAnalysis}</TooltipContent>
      </Tooltip>
    ) : (
      button
    )
  return (
    <div className="ml-auto flex items-center gap-2">
      {active && (
        <Tooltip>
          <TooltipTrigger asChild>
            <Button variant="ghost" disabled={!controls.cancel} onClick={run.cancel}>
              {spin('cancel') ?? <Square className="size-3.5" />} {t.stop}
            </Button>
          </TooltipTrigger>
          <TooltipContent>{t.stopHint}</TooltipContent>
        </Tooltip>
      )}
      {status === 'running' ? (
        <Button variant="secondary" className="min-w-28" disabled={!controls.pause} onClick={run.pause}>
          {spin('pause') ?? <Pause />} {t.pause}
        </Button>
      ) : status === 'paused' ? (
        waits(
          <Button className="min-w-28" disabled={!controls.resume} onClick={run.resume}>
            {spin('resume') ?? <Play />} {t.resume}
          </Button>,
        )
      ) : run.remaining > 0 || run.overall.total === 0 ? (
        waits(
          <Button className="min-w-36" disabled={!controls.start} onClick={() => void run.start()}>
            {spin('start') ?? <Play />} {pct > 0 ? t.continueTranslation : t.startTranslation}
          </Button>,
        )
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
  // Also re-renders the status line, the time left and the cost in the current language.
  const t = useT().translate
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
  const { review } = run
  // The review runs: its own line below has the time left and the speed.
  const reviewing = review !== null && review.status !== 'done'
  // A review from an earlier run shows only once the whole book is translated again.
  const showReview = review !== null && (reviewing || run.remaining === 0)
  const speed = reviewing ? review.perMinute : run.paragraphsPerMinute
  const times = stageTimes(book.durations, now)
  const status = phaseText(phase, book, overall.failed, reviewing)

  useEffect(() => {
    // Engines (and their capabilities) for the cost line and the effort control.
    void useEngines.getState().load()
  }, [])

  return (
    <section className="mt-10" aria-label={t.progress}>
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
            hint={state.pause?.hint ?? engine?.setup_hint ?? t.signInThenResume}
            onResume={run.resume}
            onSettings={() => useUi.getState().openSettings('engines', book.engine.id)}
            busy={run.pending !== null}
          />
        )}
        {phase === 'paused' && (
          <Notice key="paused" tone="info" label={t.paused}>
            <p>{t.pausedBody}</p>
          </Notice>
        )}
        {phase === 'job_failed' && (
          <Notice key="failed-job" tone="danger" label={t.runFailed} title={t.runStoppedByError}>
            <p className="text-[0.88rem] text-muted-foreground">
              {run.job?.reason ?? t.unknownError} {t.pickUp}
            </p>
          </Notice>
        )}
        {phase === 'interrupted' && (
          <Notice key="interrupted" tone="info" label={t.interrupted}>
            <p>{t.interruptedBody}</p>
          </Notice>
        )}
        {!running && !paused && phase !== 'starting' && book.progress.failed > 0 && (
          <FailedNotice key="failed" slug={book.slug} failed={book.progress.failed} onRetry={() => void run.start()} disabled={!run.controls.start} />
        )}
        {phase === 'done' && book.progress.failed === 0 && <DoneNotice key="done" slug={book.slug} />}
      </AnimatePresence>

      {/* One row on the last baseline: the big number, the two lines beside it (the second one
          sits on the number's baseline) and the time left on the right. */}
      <div className="flex items-baseline-last gap-5">
        <span className="sr-only">{t.percentTranslated(percentText(overall))}</span>
        <AnimatedNumber
          value={pct}
          format={(n) => `${n >= 100 ? 100 : Math.floor(n)}%`}
          className="shrink-0 font-book text-[3.4rem] leading-none font-light tracking-[-0.03em] text-foreground/90"
        />
        <div className="min-w-0 flex-1">
          <p className="truncate text-[0.95rem] text-foreground/85" data-testid="run-status" title={status}>
            {status}
          </p>
          <p className="truncate text-[0.88rem] text-muted-foreground" data-testid="run-count">
            {t.paragraphCount(formatNumber(overall.done), formatNumber(overall.total))}
          </p>
        </div>
        {(running || paused) && !reviewing && (
          <div className="shrink-0 text-right" data-testid="time-left">
            <p className="text-[0.95rem] text-foreground/85">{paused ? t.paused : formatRemaining(eta.remainingMs)}</p>
            <p className="text-[0.88rem] text-muted-foreground">
              {paused ? t.timeLeftOnResume : eta.remainingMs !== null ? t.doneAround(formatClock(now + eta.remainingMs)) : t.measuring}
            </p>
          </div>
        )}
      </div>

      <div role="progressbar" aria-label={t.bookTranslated} aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.floor(pct)} className="mt-5">
        <Bar value={pct} active={running && !reviewing} className="h-1.5" />
      </div>

      {showReview && <ReviewProgress review={review} running={running} paused={paused} now={now} />}

      <dl className="mt-5 grid grid-cols-2 gap-4 text-[0.85rem] md:grid-cols-4">
        <Stat term={reviewing ? t.review.speed : t.stats.speed}>{running && speed !== null ? t.perMinute(formatNumber(speed)) : '—'}</Stat>
        <Stat term={t.stats.sent}>
          <AnimatedNumber value={usage.input_tokens + usage.cache_read_tokens + usage.cache_write_tokens} format={(n) => formatCompact(Math.round(n))} />{' '}
          {t.tokens}
        </Stat>
        <Stat term={t.stats.received}>
          <AnimatedNumber value={usage.output_tokens} format={(n) => formatCompact(Math.round(n))} /> {t.tokens}
        </Stat>
        <Stat term={t.stats.cost}>{costText(usage, engine)}</Stat>
      </dl>

      {times && (
        <div role="group" className="mt-4" aria-label={t.times.title} data-testid="stage-times">
          <dl className="flex flex-wrap gap-x-6 gap-y-1 text-[0.85rem]">
            <TimeStat term={t.times.translation}>{formatDuration(times.translation)}</TimeStat>
            {(times.review > 0 || review !== null) && <TimeStat term={t.times.review}>{formatDuration(times.review)}</TimeStat>}
            <TimeStat term={t.times.total}>
              {formatDuration(times.total)}
              {times.preparation >= 1000 && <span className="text-muted-foreground"> ({t.times.withPreparation(formatDuration(times.preparation))})</span>}
            </TimeStat>
          </dl>
        </div>
      )}

      {(override || reconnecting) && (
        <p className="mt-4 text-[0.82rem] text-muted-foreground" role="status">
          {reconnecting ? t.reconnecting : t.demoMode}
        </p>
      )}
    </section>
  )
}

/** The review's own bar under the translation's: the checks, then the LLM pass with its time left. */
function ReviewProgress({ review, running, paused, now }: { review: NonNullable<TranslateRun['review']>; running: boolean; paused: boolean; now: number }) {
  const t = useT().translate
  const corrected = review.corrected ? ` · ${t.review.corrected(review.corrected)}` : ''
  const line =
    review.status === 'checking'
      ? t.review.checking
      : review.status === 'running'
        ? t.review.count(formatNumber(review.done), formatNumber(review.total)) + corrected
        : t.review.done + corrected
  const { remainingMs } = review.eta
  return (
    <div className="mt-6" data-testid="review-progress">
      <div className="flex items-baseline-last justify-between gap-6">
        <div className="min-w-0">
          <p className="truncate text-[0.95rem] text-foreground/85">
            {t.review.title}
            {review.pct !== null && <span className="tabular text-muted-foreground"> · {review.status === 'done' ? 100 : Math.floor(review.pct)}%</span>}
          </p>
          <p className="truncate text-[0.88rem] text-muted-foreground">{line}</p>
        </div>
        {review.status === 'running' && (running || paused) && (
          <div className="shrink-0 text-right" data-testid="review-time-left">
            <p className="text-[0.95rem] text-foreground/85">{paused ? t.paused : formatRemaining(remainingMs)}</p>
            <p className="text-[0.88rem] text-muted-foreground">
              {paused ? t.timeLeftOnResume : remainingMs !== null ? t.doneAround(formatClock(now + remainingMs)) : t.measuring}
            </p>
          </div>
        )}
      </div>
      <div
        role="progressbar"
        aria-label={t.review.bar}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={review.pct === null ? undefined : Math.floor(review.pct)}
        aria-valuetext={review.pct === null ? t.review.checking : undefined}
        className="mt-3"
      >
        <Bar value={review.pct ?? 100} active={running && review.status !== 'done'} tone={review.pct === null ? 'muted' : 'ok'} />
      </div>
    </div>
  )
}

function TimeStat({ term, children }: { term: string; children: ReactNode }) {
  return (
    <div className="flex gap-2">
      <dt className="text-faint">{term}</dt>
      <dd className="tabular text-foreground/85">{children}</dd>
    </div>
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
