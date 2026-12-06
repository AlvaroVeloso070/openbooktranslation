/**
 * "Run analysis": the analyze stage now (`POST /api/projects/{slug}/analyze`). New terms go into
 * the glossary and the style notes into `pipeline.yaml`; a toast says what changed. The Translate
 * screen's card and the Glossary and style sheet share one, so both see it running.
 */
import { useState } from 'react'
import { toast } from 'sonner'
import { getT } from '@/i18n'
import { api } from '@/lib/api/client'

export type Analysis = ReturnType<typeof useAnalysis>

/** `refresh` reloads what the analysis changed (glossary, pipeline, the book's `analyzed_at`). */
export function useAnalysis(slug: string, refresh: () => Promise<unknown>) {
  const [running, setRunning] = useState(false)

  /** Resolves `true` when the analysis ran (a failure is toasted with the server's message). */
  const run = async (): Promise<boolean> => {
    setRunning(true)
    try {
      const result = await api.analyze(slug)
      await refresh()
      const t = getT().book.analysis
      toast(t.done(result.added.length), { description: result.style_notes ? t.styleNotesUpdated : t.proposed(result.proposed) })
      return true
    } catch {
      // The toast carries the server's message (rate limit, sign-in, a running job, ...).
      return false
    } finally {
      setRunning(false)
    }
  }

  return { running, run }
}
