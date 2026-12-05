/**
 * The steps of the first-run assistant (E15-6) and which of them apply. Framework-free.
 *
 * 1. Welcome, 2. Which AI do you already use?, 3. Install (only when the chosen engine's tool is
 * not installed), 4. Sign in (only when the engine is installed but not ready: the vendor's
 * sign-in, the API key, or Ollama's model), 5. Updates (only while `updates.auto` has no
 * answer), 6. Done. Every step can be skipped; one that does not apply is passed over.
 */
import type { HealthStatus } from '@/lib/api/types'

export type StepId = 'welcome' | 'choose' | 'install' | 'signin' | 'updates' | 'done'

export const STEPS: readonly { id: StepId; label: string }[] = [
  { id: 'welcome', label: 'Welcome' },
  { id: 'choose', label: 'Your AI' },
  { id: 'install', label: 'Install' },
  { id: 'signin', label: 'Sign in' },
  { id: 'updates', label: 'Updates' },
  { id: 'done', label: 'Done' },
]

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

/** The services people know, and the engine each one means (the cards of step 2). */
export const CHOICES: readonly { engine: string; title: string; text: string }[] = [
  { engine: 'claude-subscription', title: 'Claude Pro or Max', text: 'Your Claude plan, through Claude’s own command-line tool.' },
  { engine: 'codex-cli', title: 'ChatGPT', text: 'Your ChatGPT plan, through OpenAI’s Codex CLI.' },
  { engine: 'gemini-cli', title: 'A Google account', text: 'Gemini through Google’s Gemini CLI, with a Gemini API key or a Code Assist license.' },
  { engine: 'ollama', title: 'Free and offline', text: 'Open models that run on this computer with Ollama. Needs a few GB of disk space.' },
  { engine: 'anthropic-api', title: 'An Anthropic API key', text: 'Pay as you go, with a key from the Anthropic Console.' },
]

/**
 * The engine to preselect once the statuses are known: the default engine if it is ready, else
 * the first ready one in the order of the cards; null when none is ready.
 */
export function preselect(statuses: Record<string, HealthStatus | null | undefined>, defaultEngine: string | null): string | null {
  if (defaultEngine && statuses[defaultEngine] === 'ok' && CHOICES.some((c) => c.engine === defaultEngine)) return defaultEngine
  return CHOICES.find((c) => statuses[c.engine] === 'ok')?.engine ?? null
}
