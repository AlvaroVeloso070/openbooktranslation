/**
 * The engines (`GET /api/engines`), their health and their models, for the settings window and
 * the sidebar footer. Health checks run only when asked for ("Check", "Test connection"): a check
 * may start the engine's CLI, so nothing here checks on its own. Models are fetched once per engine.
 */
import { create } from 'zustand'
import { api, type ApiError } from '@/lib/api/client'
import type { EngineHealthOut, EngineOut } from '@/lib/api/types'
import { settingsApi, type ModelList } from '@/features/settings/settingsApi'
import type { LoadStatus } from './library'

interface EngineStatusState {
  engines: EngineOut[]
  status: LoadStatus
  /** The last health check of each engine (absent until checked). */
  health: Record<string, EngineHealthOut>
  checking: Record<string, boolean>
  models: Record<string, ModelList>
  load: () => Promise<void>
  /** Check an engine now (`GET /api/engines/{id}/health`, cached 30 s by the server). */
  check: (engineId: string) => Promise<EngineHealthOut | null>
  /** Forget an engine's health (after its API key changed). */
  forget: (engineId: string) => void
  loadModels: (engineId: string, force?: boolean) => Promise<ModelList | null>
}

let inflight: Promise<void> | null = null
const modelsInflight = new Map<string, Promise<ModelList | null>>()

export const useEngineStatus = create<EngineStatusState>()((set, get) => ({
  engines: [],
  status: 'idle',
  health: {},
  checking: {},
  models: {},
  load: () => {
    if (inflight) return inflight
    if (get().status !== 'ready') set({ status: 'loading' })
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
  check: async (engineId) => {
    set((s) => ({ checking: { ...s.checking, [engineId]: true } }))
    try {
      const result = await api.engineHealth(engineId, { toast: false })
      set((s) => ({ health: { ...s.health, [engineId]: result } }))
      return result
    } catch (error) {
      // The check itself failed (server unreachable, unknown engine): say so on the card.
      const e = error as ApiError
      const result: EngineHealthOut = {
        engine: engineId,
        status: 'error',
        message: e.message,
        hint: e.hint,
        checked_at: new Date().toISOString(),
        cached: false,
      }
      set((s) => ({ health: { ...s.health, [engineId]: result } }))
      return null
    } finally {
      set((s) => ({ checking: { ...s.checking, [engineId]: false } }))
    }
  },
  forget: (engineId) =>
    set((s) => {
      const health = { ...s.health }
      delete health[engineId]
      return { health }
    }),
  loadModels: (engineId, force = false) => {
    const known = get().models[engineId]
    if (known && !force) return Promise.resolve(known)
    const running = modelsInflight.get(engineId)
    if (running) return running
    const request = settingsApi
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
}))

/** "Claude (your subscription)" → "Claude": the name without its parenthesis, for tight spaces. */
export function shortEngineName(name: string): string {
  return name.replace(/\s*\(.*\)\s*$/, '')
}

/** The model's display name from the engine's list, else the id. */
export function modelName(list: ModelList | undefined, model: string | null): string | null {
  if (!model) return null
  return list?.models.find((m) => m.id === model)?.display_name ?? model
}
