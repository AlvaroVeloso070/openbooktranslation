/**
 * The engines the server knows (`GET /api/engines`), their models (`GET .../models`) and the last
 * health check of each (`GET .../health`). One store for every screen that shows engines: the
 * Translate screen's engine and model select, the book settings sheet, Review's retranslate
 * popover, the settings window (Engines, Translation) and the sidebar footer.
 *
 * - The list and each engine's models are fetched once and kept (they change only with the
 *   server); concurrent calls share one request. The list says whether each engine looks set up
 *   (`configured`, found by the server without a health check), so the engine select lists the
 *   right engines from its first render; {@link EnginesState.refresh} fetches it again (the
 *   select does when it opens, so a tool installed or a key saved since then shows up).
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
  /** Fetch the engine list again (its `configured` flags), keeping the current one if that fails. */
  refresh: () => Promise<void>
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
let refreshing: Promise<void> | null = null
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
    refresh: () => {
      if (get().status !== 'ready') return get().load()
      if (refreshing) return refreshing
      refreshing = api
        .engines({ toast: false })
        .then(
          (engines) => set({ engines }),
          () => undefined,
        )
        .finally(() => {
          refreshing = null
        })
      return refreshing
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
      refreshing = null
      modelsInflight.clear()
      healthInflight.clear()
      set({ ...INITIAL, models: {}, health: {} })
    },
  }
})

/**
 * What the engine select makes of an engine:
 * - `ready`: it can be picked. A health check answered `ok`; or none has answered yet (or it could
 *   not run) and the server found the engine set up (`configured`: its tool is found, its API key
 *   is available).
 * - `pending`: no health answer yet and the server could not tell (`configured` null): listed as
 *   "checking", without its models, until the check answers.
 * - `unavailable`: a health check found it not installed, not signed in or not answering; or none
 *   has answered and the server found it not set up. A check that could not run does not make an
 *   engine that is not known to be configured ready.
 */
export type EngineState = 'ready' | 'pending' | 'unavailable'

export function engineState(engine: EngineOut | undefined, entry: HealthEntry | undefined): EngineState {
  const status = entry && !entry.failed ? entry.result?.status : undefined
  if (status !== undefined) return status === 'ok' ? 'ready' : 'unavailable'
  const configured = engine?.configured
  if (configured === true) return 'ready'
  if (configured === false || entry?.failed) return 'unavailable'
  return 'pending'
}

/** Whether the engine select lets people pick the engine's models ({@link engineState} is `ready`). */
export function engineReady(engine: EngineOut | undefined, entry: HealthEntry | undefined): boolean {
  return engineState(engine, entry) === 'ready'
}

/**
 * Whether the engine select lists an engine: those set up, from the first render, and those still
 * being checked; not one the server or a health check found not set up. The book's own engine stays
 * listed (its model is kept, with what is wrong), and so does an Ollama that is installed and can be
 * started from there.
 */
export function engineListed(engine: EngineOut | undefined, entry: HealthEntry | undefined, current: boolean): boolean {
  return current || engineState(engine, entry) !== 'unavailable' || entry?.result?.can_start === true
}

/** "Claude (your subscription)" → "Claude": the name without its parenthesis, for tight spaces. */
export function shortEngineName(name: string): string {
  return name.replace(/\s*\(.*\)\s*$/, '')
}

/** The display name of a model from the engine's list, or its id when the list does not have it. */
export function modelName(list: ModelList | undefined, model: string): string {
  return list?.models.find((m) => m.id === model)?.display_name ?? model
}
