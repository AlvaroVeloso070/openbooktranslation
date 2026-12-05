import { ChevronLeft, Pause, Play, RotateCcw, SlidersHorizontal, Square } from 'lucide-react'
import { AnimatePresence, motion } from 'motion/react'
import { useState } from 'react'
import { Link, useParams } from 'react-router'
import { toast } from 'sonner'
import type { ProjectOut } from '@/api/types'
import { CoverArt } from '@/components/CoverArt'
import { EngineModelSelect } from '@/components/EngineModelSelect'
import { AnimatedNumber, Bar } from '@/components/Motion'
import { Toolbar } from '@/components/Toolbar'
import { Button } from '@/components/ui/button'
import { Segmented } from '@/components/Segmented'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { estimate, formatRemaining } from '@/lib/eta'
import { BOOK_FORMAT_LABEL, formatClock, formatCompact, formatCountdown, formatDate, formatNumber, formatUsd, langName } from '@/lib/format'
import { percent } from '@/lib/progress'
import { useNow } from '@/lib/useNow'
import { cn } from '@/lib/utils'
import { engineById } from '@/mocks/engines'
import { currentChapter, remainingTokens, useLibrary, useProject, type Run } from '@/stores/library'
import { ActivityFeed } from './ActivityFeed'
import { BookSettingsSheet } from './BookSettingsSheet'
import { ChapterList } from './ChapterList'

const EFFORTS = [
  { value: 'low' as const, label: 'Low' },
  { value: 'medium' as const, label: 'Medium' },
  { value: 'high' as const, label: 'High' },
]

export function TranslatePage() {
  const { slug } = useParams()
  const p = useProject(slug)!
  const run = useLibrary((s) => s.runs[p.slug]) as Run | undefined
  const [inspector, setInspector] = useState(false)

  return (
    <>
      <Toolbar
        title={
          <Link to="/" className="flex items-center gap-1 text-muted-foreground transition-colors hover:text-foreground">
            <ChevronLeft className="size-4" />
            <span className="font-normal">Library</span>
          </Link>
        }
      >
        <Button variant="ghost" size="sm" onClick={() => setInspector(true)}>
          <SlidersHorizontal /> Book settings
        </Button>
      </Toolbar>
      <div className="flex-1 overflow-y-auto">
        <div className="mx-auto max-w-[68rem] px-10 pb-20 pt-8">
          <Header p={p} run={run} />
          <ProgressPanel p={p} run={run} />
          <div className="mt-10 grid grid-cols-1 gap-10 lg:grid-cols-[minmax(0,1fr)_20rem]">
            <ChapterList p={p} run={run} />
            <ActivityFeed p={p} run={run} />
          </div>
        </div>
      </div>
      <BookSettingsSheet p={p} open={inspector} onOpenChange={setInspector} />
    </>
  )
}

function Header({ p, run }: { p: ProjectOut; run: Run | undefined }) {
  const lib = useLibrary.getState()
  const engine = engineById(p.engine.id)
  const active = run?.status === 'running' || run?.status === 'paused'
  const pct = percent(p.progress)
  const finished = pct >= 100

  return (
    <div className="grid grid-cols-[8.5rem_minmax(0,1fr)] gap-8">
      <CoverArt slug={p.slug} title={p.title} author={p.authors[0]} url={p.cover_url} layoutId={`cover-${p.slug}`} className="w-[8.5rem]" />
      <div className="flex min-w-0 flex-col">
        <h2 className="font-book text-[2.1rem] leading-[1.1] tracking-[-0.015em] text-foreground/95">{p.title}</h2>
        <p className="mt-1.5 text-[1.02rem] text-muted-foreground">{p.authors.join(', ')}</p>
        <dl className="mt-4 flex flex-wrap gap-x-8 gap-y-2 text-[0.88rem]">
          <Fact term="Languages">
            {langName(p.source_language)} → {langName(p.target_language)}
          </Fact>
          <Fact term="Book">
            {BOOK_FORMAT_LABEL[p.source_format]}, {p.chapters} chapters
          </Fact>
          <Fact term="Added">{formatDate(p.created_at)}</Fact>
        </dl>
        <div className="mt-auto flex flex-wrap items-center gap-2 pt-5">
          <EngineModelSelect
            engine={p.engine.id}
            model={p.engine.model}
            disabled={run?.status === 'running'}
            onChange={(id, model) => {
              lib.setEngine(p.slug, { id, model })
              toast(`Using ${engineById(id).display_name} for this book`)
            }}
          />
          <Tooltip>
            <TooltipTrigger asChild>
              <span>
                <Segmented
                  size="md"
                  aria-label="Effort"
                  value={p.engine.effort}
                  disabled={!engine.supports_effort || run?.status === 'running'}
                  onValueChange={(v) => lib.setEngine(p.slug, { id: p.engine.id, model: p.engine.model, effort: v })}
                  items={EFFORTS}
                />
              </span>
            </TooltipTrigger>
            <TooltipContent>
              {engine.supports_effort
                ? 'How long the model thinks before translating. Higher is slower and more careful.'
                : `${engine.display_name} has no effort setting.`}
            </TooltipContent>
          </Tooltip>
          <div className="ml-auto flex items-center gap-2">
            {active && (
              <Button variant="ghost" onClick={() => lib.cancel(p.slug)}>
                <Square className="size-3.5" /> Stop
              </Button>
            )}
            {run?.status === 'running' ? (
              <Button variant="secondary" className="min-w-28" onClick={() => lib.pause(p.slug)}>
                <Pause /> Pause
              </Button>
            ) : run?.status === 'paused' ? (
              <Button className="min-w-28" onClick={() => lib.resume(p.slug)}>
                <Play /> Resume
              </Button>
            ) : finished ? null : (
              <Button className="min-w-36" onClick={() => lib.start(p.slug)}>
                <Play /> {pct > 0 ? 'Continue translation' : 'Start translation'}
              </Button>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}

function Fact({ term, children }: { term: string; children: React.ReactNode }) {
  return (
    <div className="flex gap-2">
      <dt className="text-faint">{term}</dt>
      <dd className="text-foreground/80">{children}</dd>
    </div>
  )
}

function ProgressPanel({ p, run }: { p: ProjectOut; run: Run | undefined }) {
  const now = useNow(1000)
  const speed = useLibrary((s) => s.speed)
  const lib = useLibrary.getState()
  const pct = percent(p.progress)
  const c = p.progress
  const running = run?.status === 'running'
  const est = run ? estimate(run.eta, remainingTokens(p), run.clock) : null
  const current = currentChapter(p)
  const rateLimited = run?.status === 'paused' && run.reason === 'rate_limit'
  const seconds = rateLimited && run.resumeAfter ? Math.max(0, Math.ceil((run.resumeAfter - now) / 1000)) : 0

  let status: React.ReactNode
  if (running) status = current >= 0 ? <>Translating {p.documents[current].title}</> : 'Finishing up'
  else if (rateLimited) status = 'Waiting for the rate limit'
  else if (run?.status === 'paused') status = 'Paused'
  else if (pct >= 100) status = 'Translated'
  else if (c.failed > 0 && c.pending === 0) status = c.failed === 1 ? '1 paragraph needs another try' : `${c.failed} paragraphs need another try`
  else if (pct > 0) status = 'Stopped'
  else status = 'Not started'

  return (
    <section className="mt-10" aria-label="Progress">
      <AnimatePresence initial={false}>
        {rateLimited && (
          <Notice
            key="rl"
            tone="warn"
            action={
              <Button size="sm" variant="outline" onClick={() => lib.resume(p.slug)}>
                Resume now
              </Button>
            }
          >
            The provider’s rate limit was reached. Translation resumes on its own in <span className="tabular font-medium">{formatCountdown(seconds)}</span>.
          </Notice>
        )}
        {!running && c.failed > 0 && (
          <Notice
            key="failed"
            tone="warn"
            action={
              <span className="flex gap-1.5">
                <Button size="sm" variant="ghost" asChild>
                  <Link to={`/books/${p.slug}/review`}>Review</Link>
                </Button>
                <Button size="sm" variant="outline" onClick={() => lib.retryFailed(p.slug)}>
                  <RotateCcw /> Retry {c.failed}
                </Button>
              </span>
            }
          >
            {c.failed === 1 ? '1 paragraph' : `${formatNumber(c.failed)} paragraphs`} could not be translated. They keep the original text until you retry them.
          </Notice>
        )}
        {pct >= 100 && c.failed === 0 && (
          <Notice
            key="done"
            tone="ok"
            action={
              <div className="flex gap-1.5">
                <Button size="sm" variant="outline" asChild>
                  <Link to={`/books/${p.slug}/preview`}>Preview</Link>
                </Button>
                <Button size="sm" asChild>
                  <Link to={`/books/${p.slug}/export`}>Export</Link>
                </Button>
              </div>
            }
          >
            The whole book is translated. Read it here or export it for your e-reader.
          </Notice>
        )}
      </AnimatePresence>

      <div className="flex items-end justify-between gap-6">
        <div className="flex items-baseline gap-5">
          <AnimatedNumber
            value={pct}
            format={(n) => `${n >= 100 ? 100 : Math.floor(n)}%`}
            className="font-book text-[3.4rem] font-light leading-none tracking-[-0.03em] text-foreground/90"
          />
          <div className="pb-1">
            <p className="text-[0.95rem] text-foreground/85">{status}</p>
            <p className="text-[0.88rem] text-muted-foreground">
              <AnimatedNumber value={c.done + c.edited} /> of {formatNumber(c.total)} paragraphs
            </p>
          </div>
        </div>
        <div className="pb-1 text-right">
          {running || run?.status === 'paused' ? (
            <>
              <p className="text-[0.95rem] text-foreground/85">{formatRemaining(est?.remainingMs ?? null)}</p>
              <p className="text-[0.88rem] text-muted-foreground">
                {est?.remainingMs != null ? (
                  <>
                    Done around {formatClock(now + est.remainingMs)}
                    {speed !== 1 && <span className="text-faint"> (simulated ×{speed})</span>}
                  </>
                ) : (
                  'Measuring the speed over the first chunks'
                )}
              </p>
            </>
          ) : null}
        </div>
      </div>

      <Bar value={pct} active={running} className="mt-5 h-1.5" />

      <dl className="mt-5 grid grid-cols-2 gap-4 text-[0.85rem] md:grid-cols-4">
        <Stat term="Speed">
          {run?.blocksPerMinute ? (
            <>
              <AnimatedNumber value={run.blocksPerMinute} /> paragraphs a minute
            </>
          ) : (
            '—'
          )}
        </Stat>
        <Stat term="Sent">
          <AnimatedNumber value={p.usage.input_tokens} format={(n) => formatCompact(n)} /> tokens
        </Stat>
        <Stat term="Received">
          <AnimatedNumber value={p.usage.output_tokens} format={(n) => formatCompact(n)} /> tokens
        </Stat>
        <Stat term="Cost">{p.usage.cost_usd === null ? formatUsd(null) : <AnimatedNumber value={p.usage.cost_usd} format={(n) => formatUsd(n)} />}</Stat>
      </dl>
    </section>
  )
}

function Stat({ term, children }: { term: string; children: React.ReactNode }) {
  return (
    <div className="border-l border-border pl-3">
      <dt className="text-faint">{term}</dt>
      <dd className="mt-0.5 text-foreground/85">{children}</dd>
    </div>
  )
}

function Notice({ tone, children, action }: { tone: 'warn' | 'ok'; children: React.ReactNode; action?: React.ReactNode }) {
  return (
    <motion.div
      layout
      initial={{ opacity: 0, height: 0, marginBottom: 0 }}
      animate={{ opacity: 1, height: 'auto', marginBottom: 24 }}
      exit={{ opacity: 0, height: 0, marginBottom: 0 }}
      transition={{ duration: 0.28, ease: [0.22, 1, 0.36, 1] }}
      className="overflow-hidden"
    >
      <div
        className={cn(
          'flex items-center gap-4 rounded-lg border px-4 py-3 text-[0.9rem]',
          tone === 'warn' ? 'border-warn/25 bg-warn/[0.07]' : 'border-ok/25 bg-ok/[0.07]',
        )}
      >
        <span className={cn('size-1.5 shrink-0 rounded-full', tone === 'warn' ? 'bg-warn' : 'bg-ok')} />
        <p className="flex-1 text-foreground/85">{children}</p>
        {action}
      </div>
    </motion.div>
  )
}
