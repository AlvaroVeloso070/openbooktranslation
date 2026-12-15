/** The settings store as a panel uses it (see {@link useSettingsPanel}). */
import { useEffect, useState } from 'react'
import { ApiError, reportError } from '@/lib/api/client'
import { getPath, setPath, unsetPath, type Json } from '@/lib/pipelineDefaults'
import { effectiveValue, useAppSettings } from '@/stores/appSettings'
import type { SettingsIn } from './settingsApi'

export type SettingsPanel = ReturnType<typeof useSettingsPanel>

/**
 * The settings store for a panel: loads it, saves changes with `PUT /api/settings`, and keeps the
 * server's 422 field errors by path (`pipeline_defaults.stages.translate.chunk_tokens`).
 */
export function useSettingsPanel() {
  const settings = useAppSettings((s) => s.settings)
  const presets = useAppSettings((s) => s.presets)
  const schema = useAppSettings((s) => s.schema)
  const status = useAppSettings((s) => s.status)
  const loadError = useAppSettings((s) => s.error)
  const [errors, setErrors] = useState<Record<string, string>>({})
  const [formError, setFormError] = useState<string | null>(null)

  useEffect(() => {
    void useAppSettings.getState().load()
  }, [])

  /** Save `patch`; `paths` are the fields it touches (their old errors, and those of their parts, are cleared). */
  const save = async (patch: SettingsIn, paths: string[]): Promise<boolean> => {
    setFormError(null)
    const touches = (path: string) => paths.some((p) => path === p || path.startsWith(`${p}.`))
    try {
      await useAppSettings.getState().save(patch)
      setErrors((e) => Object.fromEntries(Object.entries(e).filter(([path]) => !touches(path))))
      return true
    } catch (error) {
      if (error instanceof ApiError && error.status === 422) {
        const next: Record<string, string> = {}
        for (const field of error.fields) next[field.path] = field.message
        // An error on a field this panel does not show goes on top of the panel.
        const shown = Object.keys(next).some(touches)
        setErrors((e) => ({ ...Object.fromEntries(Object.entries(e).filter(([path]) => !touches(path))), ...next }))
        if (!shown) setFormError(error.message)
      } else reportError(error)
      return false
    }
  }

  const currentDefaults = (): Json => (useAppSettings.getState().settings?.pipeline_defaults ?? {}) as Json

  return {
    settings,
    schema,
    status,
    loadError,
    errors,
    formError,
    save,
    /** The value new books get at `path` of `pipeline.yaml`. */
    effective: (path: string) => effectiveValue({ settings, presets, schema }, path),
    /** Whether `pipeline_defaults` sets `path` (else the preset decides). */
    isSet: (path: string) => getPath(settings?.pipeline_defaults, path) !== undefined,
    /** Set one key of `pipeline_defaults`. */
    setDefault: (path: string, value: unknown) => save({ pipeline_defaults: setPath(currentDefaults(), path, value) }, [`pipeline_defaults.${path}`]),
    /** Remove keys from `pipeline_defaults`, so the preset decides again. */
    resetDefaults: (paths: string[]) =>
      save(
        { pipeline_defaults: paths.reduce((data, path) => unsetPath(data, path), currentDefaults()) },
        paths.map((p) => `pipeline_defaults.${p}`),
      ),
    error: (path: string) => errors[path] ?? null,
  }
}
