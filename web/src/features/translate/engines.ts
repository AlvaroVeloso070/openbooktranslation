/**
 * The engines the server knows (`GET /api/engines`), their models (`GET .../models`) and their
 * health (`GET .../health`), for the engine and model select.
 *
 * Health checks run only when asked for ({@link useEngines.check}): the `claude-subscription`
 * and `gemini-cli` checks send one tiny request with the user's plan, so the select checks when
 * it opens, not when a screen loads. A result is reused for a minute (the server caches it for
 * 30 s as well). With `obt serve --engine-override fake` nothing is checked: every job runs on
 * the fake engine.
 */
import { create } from 'zustand'
import { call, client } from '@/lib/api/client'
import type { components } from '@/lib/api/schema'
import type { EngineHealthOut, EngineOut } from '@/lib/api/types'

export type ModelList = components['schemas']['ModelList']
export type ModelInfo = components['schemas']['ModelInfo']

/** How long a health result is reused before the select checks again. */
export const HEALTH_TTL_MS = 60_000

export interface HealthEntry {
  /** The last answer, if any. */
  result: EngineHealthOut | null
  checking: boolean
  /** When the last check finished (ms since the epoch). */
  at: number
  /** The check itself failed (network, unknown engine). */
  failed: boolean
}

interface EnginesState {
  engines: EngineOut[]
  status: 'idle' | 'loading' | 'ready' | 'error'
  models: Record<string, ModelList | undefined>
  health: Record<string, HealthEntry | undefined>
  /** Load the engines and the models of each (no health checks). Concurrent calls share one request. */
  load: () => Promise<void>
  /** Check the health of these engines, unless a recent result exists (`force` checks anyway). */
  check: (ids: readonly string[], force?: boolean) => Promise<void>
  reset: () => void
}

let inflight: Promise<void> | null = null

export const fetchModels = (engineId: string) =>
  call(() => client.GET('/api/engines/{engine_id}/models', { params: { path: { engine_id: engineId } } }), { toast: false })

export const useEngines = create<EnginesState>()((set, get) => ({
  engines: [],
  status: 'idle',
  models: {},
  health: {},
  load: () => {
    if (inflight) return inflight
    if (get().status === 'ready') return Promise.resolve()
    set({ status: 'loading' })
    inflight = call(() => client.GET('/api/engines'), { toast: false })
      .then(async (engines) => {
        set({ engines, status: 'ready' })
        const lists = await Promise.all(engines.map((e) => fetchModels(e.id).catch(() => undefined)))
        set({ models: Object.fromEntries(engines.map((e, i) => [e.id, lists[i]])) })
      })
      .catch(() => set({ status: 'error' }))
      .finally(() => {
        inflight = null
      })
    return inflight
  },
  check: async (ids, force = false) => {
    const now = Date.now()
    const due = ids.filter((id) => {
      const entry = get().health[id]
      if (!entry) return true
      if (entry.checking) return false
      return force || now - entry.at > HEALTH_TTL_MS
    })
    if (due.length === 0) return
    const patch = (id: string, value: Partial<HealthEntry>) =>
      set((s) => {
        const previous: HealthEntry = s.health[id] ?? { result: null, checking: false, at: 0, failed: false }
        return { health: { ...s.health, [id]: { ...previous, ...value } } }
      })
    for (const id of due) patch(id, { checking: true })
    await Promise.all(
      due.map((id) =>
        call(() => client.GET('/api/engines/{engine_id}/health', { params: { path: { engine_id: id } } }), { toast: false }).then(
          (result) => patch(id, { result, checking: false, at: Date.now(), failed: false }),
          () => patch(id, { checking: false, at: Date.now(), failed: true }),
        ),
      ),
    )
  },
  reset: () => {
    inflight = null
    set({ engines: [], status: 'idle', models: {}, health: {} })
  },
}))

export type EngineKind = 'subscription' | 'cli' | 'api' | 'local' | 'test'

export function engineKind(engine: EngineOut): EngineKind {
  if (engine.subscription_based) return 'subscription'
  if (engine.id === 'fake') return 'test'
  if (engine.id === 'ollama') return 'local'
  // A vendor's command-line tool signs in on its own (a plan or a key, ADR 0002).
  if (engine.id.endsWith('-cli')) return 'cli'
  return 'api'
}

export const ENGINE_KIND_LABEL: Record<EngineKind, string> = {
  subscription: 'Your subscription',
  cli: 'Its own sign-in',
  api: 'API key',
  local: 'On this computer',
  test: 'For testing',
}

/** Whether an engine can be picked: not when a check said it is not set up. */
export function engineReady(entry: HealthEntry | undefined): boolean {
  const status = entry?.result?.status
  return status === undefined || status === 'ok'
}

/** What a failed health check means, in a few words. */
export const HEALTH_LABEL = {
  ok: 'Ready',
  not_installed: 'Not installed',
  auth_required: 'Needs setup',
  error: 'Not responding',
} as const

/** The display name of a model, or its id when the list does not have it. */
export function modelName(list: ModelList | undefined, model: string): string {
  return list?.models.find((m) => m.id === model)?.display_name ?? model
}
