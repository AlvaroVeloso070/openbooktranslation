/**
 * The engines the server knows (`GET /api/engines`), their models (`GET .../models`) and the last
 * health check of each (`GET .../health`). One store for every screen that shows engines: the
 * Translate screen's engine and model select, the book settings sheet, Review's retranslate
 * popover, the settings window (Engines, Translation) and the sidebar footer.
 *
 * - The list and each engine's models are fetched once and kept (they change only with the
 *   server); concurrent calls share one request.
 * - Health checks run only when asked for ({@link EnginesState.check}): the `claude-subscription`
 *   and `gemini-cli` checks send a tiny request with the user's plan and may start a CLI, so
 *   nothing checks when a screen loads. The select reuses a result for {@link HEALTH_TTL_MS}
 *   (the server caches it for 30 s as well); "Check now" and "Test connection" always ask.
 * - Holds no credential.
 */
import { create } from 'zustand'
import { api, type ApiError } from '@/lib/api/client'
import type { EngineHealthOut, EngineOut, ModelList } from '@/lib/api/types'
import type { LoadStatus } from './library'

/** How long the engine select reuses a health result before it checks again. */
export const HEALTH_TTL_MS = 60_000

export interface HealthEntry {
  /** The last answer; when the check itself failed (network, unknown engine), an `error` result saying so. */
  result: EngineHealthOut | null
  checking: boolean
  /** When the last check finished (ms since the epoch); 0 before the first. */
  at: number
  /** The check itself failed: the engine's state is unknown. */
  failed: boolean
}

interface EnginesState {
  engines: EngineOut[]
  status: LoadStatus
  /** Each engine's models, once fetched (absent while unknown or when the request failed). */
  models: Record<string, ModelList | undefined>
  health: Record<string, HealthEntry | undefined>
  /** Fetch the engine list (once; concurrent calls share one request). */
  load: () => Promise<void>
  /** Fetch an engine's models (once unless `force`; concurrent calls share one request). Null on failure. */
  loadModels: (engineId: string, force?: boolean) => Promise<ModelList | null>
  /** The engine list, then the models of every engine. */
  loadAll: () => Promise<void>
  /**
   * Check an engine's health now, or reuse a result younger than `maxAge` ms; a check already
   * running is joined. Resolves with the server's answer, or null when the check itself failed.
   * `fresh` also skips the server's cache (the sign-in wait asks so every 5 seconds).
   */
  check: (engineId: string, maxAge?: number, fresh?: boolean) => Promise<EngineHealthOut | null>
  /** Forget an engine's health (after its API key changed). */
  forget: (engineId: string) => void
  /** Back to the first state (tests). */
  reset: () => void
}

let inflight: Promise<void> | null = null
const modelsInflight = new Map<string, Promise<ModelList | null>>()
const healthInflight = new Map<string, Promise<EngineHealthOut | null>>()

const INITIAL = { engines: [] as EngineOut[], status: 'idle' as LoadStatus, models: {}, health: {} }

export const useEngines = create<EnginesState>()((set, get) => {
  const patchHealth = (id: string, value: Partial<HealthEntry>) =>
    set((s) => {
      const previous: HealthEntry = s.health[id] ?? { result: null, checking: false, at: 0, failed: false }
      return { health: { ...s.health, [id]: { ...previous, ...value } } }
    })

  return {
    ...INITIAL,
    load: () => {
      if (inflight) return inflight
      if (get().status === 'ready') return Promise.resolve()
      set({ status: 'loading' })
      inflight = api
        .engines({ toast: false })
        .then(
          (engines) => set({ engines, status: 'ready' }),
          () => set({ status: 'error' }),
        )
        .finally(() => {
          inflight = null
        })
      return inflight
    },
    loadModels: (engineId, force = false) => {
      const known = get().models[engineId]
      if (known && !force) return Promise.resolve(known)
      const running = modelsInflight.get(engineId)
      if (running) return running
      const request = api
        .models(engineId, { toast: false })
        .then(
          (list) => {
            set((s) => ({ models: { ...s.models, [engineId]: list } }))
            return list
          },
          () => null,
        )
        .finally(() => modelsInflight.delete(engineId))
      modelsInflight.set(engineId, request)
      return request
    },
    loadAll: async () => {
      await get().load()
      await Promise.all(get().engines.map((e) => get().loadModels(e.id)))
    },
    check: (engineId, maxAge = 0, fresh = false) => {
      const running = healthInflight.get(engineId)
      if (running) return running
      const entry = get().health[engineId]
      if (entry && entry.at > 0 && Date.now() - entry.at < maxAge) return Promise.resolve(entry.failed ? null : entry.result)
      patchHealth(engineId, { checking: true })
      const request = api
        .engineHealth(engineId, { toast: false }, fresh)
        .then(
          (result) => {
            patchHealth(engineId, { result, checking: false, at: Date.now(), failed: false })
            return result
          },
          (error: ApiError) => {
            // Say so on the engine's card: the check could not run.
            const result: EngineHealthOut = {
              engine: engineId,
              status: 'error',
              message: error.message,
              hint: error.hint,
              can_start: false,
              checked_at: new Date().toISOString(),
              cached: false,
            }
            patchHealth(engineId, { result, checking: false, at: Date.now(), failed: true })
            return null
          },
        )
        .finally(() => healthInflight.delete(engineId))
      healthInflight.set(engineId, request)
      return request
    },
    forget: (engineId) =>
      set((s) => {
        const health = { ...s.health }
        delete health[engineId]
        return { health }
      }),
    reset: () => {
      inflight = null
      modelsInflight.clear()
      healthInflight.clear()
      set({ ...INITIAL, models: {}, health: {} })
    },
  }
})

/**
 * Whether the engine select lets people pick an engine: not when a check said it is not set up.
 * An engine never checked, or whose check could not run, stays available.
 */
export function engineReady(entry: HealthEntry | undefined): boolean {
  if (!entry || entry.failed) return true
  const status = entry.result?.status
  return status === undefined || status === 'ok'
}

/**
 * Whether the engine select lists an engine: only those set up, so not one a check found not
 * installed, not signed in or not answering. The book's own engine stays listed (its model is
 * kept), and so does an Ollama that is installed and can be started from there.
 */
export function engineListed(entry: HealthEntry | undefined, current: boolean): boolean {
  return current || engineReady(entry) || entry?.result?.can_start === true
}

/** "Claude (your subscription)" → "Claude": the name without its parenthesis, for tight spaces. */
export function shortEngineName(name: string): string {
  return name.replace(/\s*\(.*\)\s*$/, '')
}

/** The display name of a model from the engine's list, or its id when the list does not have it. */
export function modelName(list: ModelList | undefined, model: string): string {
  return list?.models.find((m) => m.id === model)?.display_name ?? model
}
