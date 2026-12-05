import { useEffect, useMemo, useState } from 'react'
import { api } from '@/lib/api/client'
import type { components } from '@/lib/api/schema'
import type { EngineOut } from '@/lib/api/types'
import { reviewApi } from './reviewApi'

type ModelInfo = components['schemas']['ModelInfo']

export interface EngineModels {
  /** The models of the book's engine (empty while loading or when the engine lists none). */
  models: ModelInfo[]
  /** Why the list is empty, when the engine says (Ollama not running, ...). */
  reason: string | null
  /** An engine's name for people ("Claude (subscription)"), or its id. */
  engineName: (id: string) => string
  /** A model's name for people, or its id. */
  modelName: (id: string) => string
}

/** The engines and the models of the book's engine (`GET /api/engines`, `GET /api/engines/{id}/models`). */
export function useEngineModels(engineId: string): EngineModels {
  const [engines, setEngines] = useState<EngineOut[]>([])
  const [list, setList] = useState<{ engine: string; models: ModelInfo[]; reason: string | null } | null>(null)

  useEffect(() => {
    let live = true
    api.engines({ toast: false }).then(
      (items) => live && setEngines(items),
      () => {},
    )
    reviewApi.models(engineId, { toast: false }).then(
      (result) => live && setList({ engine: engineId, models: result.models, reason: result.unavailable_reason ?? null }),
      () => live && setList({ engine: engineId, models: [], reason: null }),
    )
    return () => {
      live = false
    }
  }, [engineId])

  const current = list?.engine === engineId ? list : null
  return useMemo(
    () => ({
      models: current?.models ?? [],
      reason: current?.reason ?? null,
      engineName: (id: string) => engines.find((e) => e.id === id)?.display_name ?? id,
      modelName: (id: string) => current?.models.find((m) => m.id === id)?.display_name ?? id,
    }),
    [engines, current],
  )
}
