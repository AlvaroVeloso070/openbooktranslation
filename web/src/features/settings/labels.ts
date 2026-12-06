/**
 * Words the settings window (and the sidebar footer) uses for API values, in the current
 * language. The tables follow a change of language (`localized`); a component showing them calls
 * `useT()` so it re-renders then.
 */
import { getT, localized } from '@/i18n'
import type { EngineOut, HealthStatus } from '@/lib/api/types'
import type { SettingSource } from './settingsApi'

/** The built-in presets, as the import sheet names them; other presets show their own name. */
export const PRESET_NAME: Record<string, string> = localized<Record<string, string>>((t) => t.settings.presets)
export const presetName = (name: string) => PRESET_NAME[name] ?? name

const HEALTH_TONE: Record<HealthStatus, string> = {
  ok: 'text-ok bg-ok/12',
  auth_required: 'text-warn bg-warn/12',
  not_installed: 'text-muted-foreground bg-foreground/[0.06]',
  error: 'text-destructive bg-destructive/12',
}

export const HEALTH_TEXT: Record<HealthStatus, { label: string; tone: string }> = localized((t) => ({
  ok: { label: t.settings.health.ok, tone: HEALTH_TONE.ok },
  auth_required: { label: t.settings.health.auth_required, tone: HEALTH_TONE.auth_required },
  not_installed: { label: t.settings.health.not_installed, tone: HEALTH_TONE.not_installed },
  error: { label: t.settings.health.error, tone: HEALTH_TONE.error },
}))

/** How an engine is paid for or where it runs. */
export function engineKind(engine: EngineOut): string {
  const kind = getT().settings.kind
  if (engine.id === 'ollama') return kind.local
  if (engine.id === 'fake') return kind.demo
  if (engine.subscription_based) return kind.subscription
  return kind.payPerUse
}

export const SOURCE_TEXT: Record<SettingSource, string> = localized((t) => t.settings.source)
