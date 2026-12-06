/**
 * The steps of the first-run assistant (E15-6) and which of them apply. Framework-free.
 *
 * 1. Welcome, 2. Which AI do you already use?, 3. Install (only when the chosen engine's tool is
 * not installed), 4. Sign in (only when the engine is installed but not ready: the vendor's
 * sign-in, the API key, or Ollama's model), 5. Updates (only while `updates.auto` has no
 * answer), 6. Done. Every step can be skipped; one that does not apply is passed over.
 *
 * The steps' names and the cards' words are in the `onboarding` messages (`steps`, `choices`),
 * looked up by id when the assistant renders.
 */
import type { HealthStatus } from '@/lib/api/types'

export type StepId = 'welcome' | 'choose' | 'install' | 'signin' | 'updates' | 'done'

export const STEPS: readonly { id: StepId }[] = [{ id: 'welcome' }, { id: 'choose' }, { id: 'install' }, { id: 'signin' }, { id: 'updates' }, { id: 'done' }]

export interface StepContext {
  /** The engine picked in step 2 (null: none). */
  engine: string | null
  /** Its last health status (null: not known yet). */
  status: HealthStatus | null
  /** Whether `updates.auto` already has an answer. */
  updatesAnswered: boolean
}

/** Whether `step` has something to do in `ctx` (else the assistant passes it over). */
export function applies(step: StepId, ctx: StepContext): boolean {
  switch (step) {
    case 'install':
      return ctx.engine !== null && ctx.status === 'not_installed'
    case 'signin':
      return ctx.engine !== null && ctx.status !== 'ok' && ctx.status !== 'not_installed'
    case 'updates':
      return !ctx.updatesAnswered
    default:
      return true
  }
}

/** The step after `current` that applies (Done at the latest). */
export function nextStep(current: StepId, ctx: StepContext): StepId {
  const index = STEPS.findIndex((s) => s.id === current)
  for (const step of STEPS.slice(index + 1)) if (applies(step.id, ctx)) return step.id
  return 'done'
}

/** The engines of the cards of step 2 (each card's title and text name the service people know). */
export type ChoiceEngine = 'claude-subscription' | 'codex-cli' | 'gemini-cli' | 'ollama' | 'anthropic-api'

/** The services people know, and the engine each one means (the cards of step 2, in order). */
export const CHOICES: readonly { engine: ChoiceEngine }[] = [
  { engine: 'claude-subscription' },
  { engine: 'codex-cli' },
  { engine: 'gemini-cli' },
  { engine: 'ollama' },
  { engine: 'anthropic-api' },
]

/**
 * The engine to preselect once the statuses are known: the default engine if it is ready, else
 * the first ready one in the order of the cards; null when none is ready.
 */
export function preselect(statuses: Record<string, HealthStatus | null | undefined>, defaultEngine: string | null): string | null {
  if (defaultEngine && statuses[defaultEngine] === 'ok' && CHOICES.some((c) => c.engine === defaultEngine)) return defaultEngine
  return CHOICES.find((c) => statuses[c.engine] === 'ok')?.engine ?? null
}
