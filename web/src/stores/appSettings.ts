/**
 * The app's settings (`GET/PUT /api/settings`, E12-2), with the presets and the pipeline schema
 * the settings window needs to show the values new books will get. Shared by the settings panels
 * and the sidebar footer. Holds no credential (the API key never goes through a store).
 */
import { create } from 'zustand'
import { api, type ApiError } from '@/lib/api/client'
import type { PresetOut } from '@/lib/api/types'
import { getPath, schemaField, type Json } from '@/lib/pipelineDefaults'
import { settingsApi, type SettingsIn, type SettingsOut } from '@/features/settings/settingsApi'
import type { LoadStatus } from './library'

/** The preset new books get when neither the import nor the settings name one (backend: `DEFAULT_PRESET`). */
export const FALLBACK_PRESET = 'fast'
/** The engine of the built-in presets, used when `default_engine` is not set. */
const FALLBACK_ENGINE = 'claude-subscription'

interface AppSettingsState {
  settings: SettingsOut | null
  presets: PresetOut[]
  /** The JSON schema of `pipeline.yaml`, for bounds and defaults (null until loaded or if it failed). */
  schema: Json | null
  status: LoadStatus
  error: ApiError | null
  /** Fetch the settings (and once, the presets and schema). Concurrent calls share one request. */
  load: () => Promise<void>
  /**
   * Change settings (`PUT /api/settings`, a partial merge) and keep the answer. Rejects with the
   * {@link ApiError} without a toast: a 422 carries `fields` for the form.
   */
  save: (patch: SettingsIn) => Promise<SettingsOut>
  /** Back to the first state (tests). */
  reset: () => void
}

let inflight: Promise<void> | null = null
/** Bumped by every save: a load that started before a save must not bring back the old values. */
let saves = 0

export const useAppSettings = create<AppSettingsState>()((set, get) => ({
  settings: null,
  presets: [],
  schema: null,
  status: 'idle',
  error: null,
  load: () => {
    if (inflight) return inflight
    if (get().status !== 'ready') set({ status: 'loading' })
    const first = get().presets.length === 0
    const savesAtStart = saves
    inflight = Promise.all([
      settingsApi.settings({ toast: false }),
      first ? api.presets({ toast: false }).catch(() => []) : Promise.resolve(get().presets),
      get().schema ? Promise.resolve(get().schema) : settingsApi.pipelineSchema({ toast: false }).catch(() => null),
    ])
      .then(
        ([settings, presets, schema]) =>
          // A save answered meanwhile: its settings are newer than this answer.
          set(savesAtStart === saves ? { settings, presets, schema, status: 'ready', error: null } : { presets, schema }),
        (error: ApiError) => set({ status: 'error', error }),
      )
      .finally(() => {
        inflight = null
      })
    return inflight
  },
  save: async (patch) => {
    saves += 1
    const settings = await settingsApi.saveSettings(patch, { toast: false })
    saves += 1
    set({ settings, status: 'ready', error: null })
    return settings
  },
  reset: () => {
    inflight = null
    set({ settings: null, presets: [], schema: null, status: 'idle', error: null })
  },
}))

/** The full configuration of the preset new books start from. */
export function presetConfig(settings: SettingsOut | null, presets: PresetOut[]): Json | null {
  const name = settings?.default_preset ?? FALLBACK_PRESET
  return (presets.find((p) => p.name === name)?.config as Json | undefined) ?? null
}

/**
 * The value new books get at `path` of `pipeline.yaml`: `pipeline_defaults`, else the default
 * preset's, else the schema default.
 */
export function effectiveValue(state: Pick<AppSettingsState, 'settings' | 'presets' | 'schema'>, path: string): unknown {
  const own = getPath(state.settings?.pipeline_defaults, path)
  if (own !== undefined) return own
  const preset = getPath(presetConfig(state.settings, state.presets), path)
  if (preset !== undefined) return preset
  return schemaField(state.schema, path)?.default
}

/** The engine and model of new books (`default_engine`/`default_model`, else the preset's). */
export function defaultEngine(state: Pick<AppSettingsState, 'settings' | 'presets'>): { id: string; model: string | null } {
  const preset = presetConfig(state.settings, state.presets)
  const id = state.settings?.default_engine ?? (getPath(preset, 'engine.id') as string | undefined) ?? FALLBACK_ENGINE
  const presetModel = getPath(preset, 'engine.model') as string | undefined
  const model = state.settings?.default_model ?? (state.settings?.default_engine ? null : (presetModel ?? null))
  return { id, model }
}
