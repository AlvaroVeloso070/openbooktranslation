import { useEffect, useMemo } from 'react'
import type { ModelInfo } from '@/lib/api/types'
import { modelName, useEngines } from '@/stores/engines'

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

/** The engines and the models of the book's engine, from the shared engines store (`@/stores/engines`). */
export function useEngineModels(engineId: string): EngineModels {
  const engines = useEngines((s) => s.engines)
  const list = useEngines((s) => s.models[engineId])

  useEffect(() => {
    void useEngines.getState().load()
    void useEngines.getState().loadModels(engineId)
  }, [engineId])

  return useMemo(
    () => ({
      models: list?.models ?? [],
      reason: list?.unavailable_reason ?? null,
      engineName: (id: string) => engines.find((e) => e.id === id)?.display_name ?? id,
      modelName: (id: string) => modelName(list, id),
    }),
    [engines, list],
  )
}
