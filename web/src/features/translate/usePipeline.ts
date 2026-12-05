/**
 * The book's `pipeline.yaml` (`GET/PUT /api/projects/{slug}/pipeline`) for the Translate screen's
 * engine, model and effort controls. A running job keeps the settings it started with; a resumed
 * or new job uses the saved ones.
 */
import { useCallback, useEffect, useState } from 'react'
import { api, reportError } from '@/lib/api/client'
import type { PipelineConfig } from '@/lib/api/types'

type EngineConfig = PipelineConfig['engine']

export function usePipeline(slug: string) {
  const [config, setConfig] = useState<PipelineConfig | null>(null)
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    let live = true
    api.pipeline(slug, { toast: false }).then(
      (c) => live && setConfig(c),
      () => undefined, // the controls stay disabled; the settings sheet shows the error
    )
    return () => {
      live = false
    }
  }, [slug])

  /** Save new engine settings; resolves with the stored configuration, or `null` on failure (toasted). */
  const saveEngine = useCallback(
    async (patch: Partial<EngineConfig>): Promise<PipelineConfig | null> => {
      if (!config) return null
      setSaving(true)
      try {
        const stored = await api.savePipeline(slug, { ...config, engine: { ...config.engine, ...patch } }, { toast: false })
        setConfig(stored)
        return stored
      } catch (error) {
        reportError(error)
        return null
      } finally {
        setSaving(false)
      }
    },
    [config, slug],
  )

  return { config, setConfig, saving, saveEngine }
}
