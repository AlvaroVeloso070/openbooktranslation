/**
 * The Translate screen's "Glossary and style" card: how many glossary terms the book has (and how
 * many came from the analysis), whether it has style notes, when it was analyzed, and the buttons
 * to run the analysis and to open the Glossary and style sheet. Before any analysis, with nothing
 * in the glossary, it says what the analysis does instead.
 */
import { BookA, Loader2, Sparkles } from 'lucide-react'
import { useId } from 'react'
import { Button } from '@/components/ui/button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import type { Analysis } from '@/features/book/useAnalysis'
import { useT } from '@/i18n'
import type { GlossaryEntry, PipelineConfig, ProjectOut } from '@/lib/api/types'
import { formatDateTime } from '@/lib/format'

interface Props {
  book: ProjectOut
  /** The glossary (`null` until loaded). */
  entries: GlossaryEntry[] | null
  config: PipelineConfig | null
  analysis: Analysis
  /** A translation runs: the analysis must wait. */
  jobRunning: boolean
  onEdit: () => void
}

export function AnalysisCard({ book, entries, config, analysis, jobRunning, onEdit }: Props) {
  // Also re-renders the date in the current language.
  const t = useT().book.analysis
  const id = useId()
  const notes = (config?.stages.analyze?.style_notes ?? '').trim()
  const analyzed = book.analyzed_at
  const fresh = !analyzed && entries !== null && entries.length === 0 && !notes
  // A job runs the analysis first while the book has never been analyzed.
  const auto = !analyzed && !!config?.stages.analyze?.enabled
  const fromAnalysis = entries?.filter((e) => e.source === 'analyze').length ?? 0

  let status: string
  if (analysis.running) status = t.running
  else if (fresh) status = auto ? `${t.intro} ${t.autoRuns}` : t.intro
  else {
    const parts: string[] = []
    if (entries) parts.push(fromAnalysis > 0 ? `${t.terms(entries.length)} (${t.fromAnalysis(fromAnalysis)})` : t.terms(entries.length))
    parts.push(notes ? t.withStyleNotes : t.noStyleNotes)
    parts.push(analyzed ? t.analyzedOn(formatDateTime(analyzed)) : t.notAnalyzed)
    status = parts.join(' · ') + (auto ? `. ${t.autoRuns}` : '')
  }

  const runButton = (
    <Button variant={fresh ? 'secondary' : 'outline'} size="sm" disabled={analysis.running || jobRunning} onClick={() => void analysis.run()}>
      {analysis.running ? <Loader2 className="animate-spin" /> : <Sparkles />} {analyzed ? t.runAgain : t.run}
    </Button>
  )

  return (
    <section aria-labelledby={id} className="mt-8 flex flex-wrap items-center gap-x-6 gap-y-3 rounded-xl border border-border bg-card/50 px-4 py-3">
      <Sparkles className="size-4 shrink-0 self-start text-primary mt-0.5" aria-hidden />
      <div className="min-w-0 flex-1 basis-80">
        <h3 id={id} className="text-[0.92rem] font-semibold">
          {t.title}
        </h3>
        <p className="mt-0.5 text-[0.85rem] leading-relaxed text-muted-foreground" data-testid="analysis-status" aria-live="polite">
          {status}
        </p>
      </div>
      <div className="flex items-center gap-2">
        {jobRunning ? (
          <Tooltip>
            <TooltipTrigger asChild>
              <span>{runButton}</span>
            </TooltipTrigger>
            <TooltipContent>{t.waits}</TooltipContent>
          </Tooltip>
        ) : (
          runButton
        )}
        <Button variant="ghost" size="sm" onClick={onEdit}>
          <BookA /> {t.edit}
        </Button>
      </div>
    </section>
  )
}
