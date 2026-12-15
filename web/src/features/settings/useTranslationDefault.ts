/** The engine and model new books translate with (`default_engine`/`default_model`, else the preset's). */
import { defaultEngine, useAppSettings } from '@/stores/appSettings'
import { useEngines } from '@/stores/engines'
import type { SettingsPanel } from './useSettingsPanel'

/** The engine and model new books translate with: the model is the engine's own default when none is saved. */
export function useTranslationDefault(panel: SettingsPanel): { id: string; model: string } {
  const presets = useAppSettings((s) => s.presets)
  const current = defaultEngine({ settings: panel.settings, presets })
  const list = useEngines((s) => s.models[current.id])
  return { id: current.id, model: current.model ?? list?.models.find((m) => m.default)?.id ?? '' }
}
