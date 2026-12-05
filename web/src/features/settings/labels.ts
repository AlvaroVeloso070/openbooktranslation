/** Words the settings window (and the sidebar footer) uses for API values. */
import type { EngineOut, HealthStatus } from '@/lib/api/types'
import type { SettingSource } from './settingsApi'

/** The built-in presets, as the import sheet names them; other presets show their own name. */
export const PRESET_NAME: Record<string, string> = { fast: 'Quick', quality: 'Careful' }
export const presetName = (name: string) => PRESET_NAME[name] ?? name

export const HEALTH_TEXT: Record<HealthStatus, { label: string; tone: string }> = {
  ok: { label: 'Ready', tone: 'text-ok bg-ok/12' },
  auth_required: { label: 'Needs sign-in', tone: 'text-warn bg-warn/12' },
  not_installed: { label: 'Not installed', tone: 'text-muted-foreground bg-foreground/[0.06]' },
  error: { label: 'Not responding', tone: 'text-destructive bg-destructive/12' },
}

/** How an engine is paid for or where it runs. */
export function engineKind(engine: EngineOut): string {
  if (engine.id === 'ollama') return 'Runs on this computer'
  if (engine.id === 'fake') return 'For tests and demos'
  if (engine.subscription_based) return 'Uses your subscription'
  return 'Pay per use'
}

export const SOURCE_TEXT: Record<SettingSource, string> = {
  flag: 'set by a command-line option',
  env: 'set by an environment variable',
  file: 'from settings.yaml',
  default: 'the default',
}
