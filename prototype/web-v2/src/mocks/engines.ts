/**
 * Engines and their models. The backend has no model list yet (PROPOSED:
 * `GET /engines/{id}/models`); this is what that endpoint would return. Ollama's list would come
 * from the local server's `/api/tags`.
 */
import type { EngineId, EngineModel, EngineOut } from '@/api/types'

export const ENGINES: EngineOut[] = [
  {
    id: 'claude-subscription',
    display_name: 'Claude',
    kind: 'subscription',
    setup_hint: 'Uses the Claude plan you are signed in to on this computer.',
    supports_effort: true,
  },
  {
    id: 'anthropic-api',
    display_name: 'Anthropic API',
    kind: 'api',
    setup_hint: 'Pay per use with an API key from the Anthropic Console.',
    supports_effort: true,
  },
  {
    id: 'codex-cli',
    display_name: 'OpenAI Codex',
    kind: 'subscription',
    setup_hint: 'Uses the ChatGPT plan you signed in to with the Codex CLI.',
    supports_effort: true,
  },
  {
    id: 'gemini-cli',
    display_name: 'Gemini',
    kind: 'subscription',
    setup_hint: 'Uses the Google account you signed in to with the Gemini CLI.',
    supports_effort: false,
  },
  {
    id: 'ollama',
    display_name: 'Ollama',
    kind: 'local',
    setup_hint: 'Runs open models on this computer. Nothing leaves your machine.',
    supports_effort: false,
  },
]

const CLAUDE_MODELS: EngineModel[] = [
  { id: 'claude-opus-5-5', label: 'Opus 5.5', hint: 'Best quality' },
  { id: 'claude-sonnet-5-5', label: 'Sonnet 5.5', hint: 'Balanced' },
  { id: 'claude-haiku-5-5', label: 'Haiku 5.5', hint: 'Fastest' },
]

export const MODELS: Record<EngineId, EngineModel[]> = {
  'claude-subscription': CLAUDE_MODELS,
  'anthropic-api': CLAUDE_MODELS,
  'codex-cli': [{ id: 'default', label: 'Codex default', hint: 'The model set in your Codex config' }],
  'gemini-cli': [
    { id: 'auto', label: 'Auto', hint: 'Gemini picks per request' },
    { id: 'pro', label: 'Pro', hint: 'Best quality' },
    { id: 'flash', label: 'Flash', hint: 'Balanced' },
    { id: 'flash-lite', label: 'Flash-Lite', hint: 'Fastest' },
  ],
  ollama: [
    { id: 'qwen3:14b', label: 'qwen3:14b', hint: '9.3 GB' },
    { id: 'gemma3:27b', label: 'gemma3:27b', hint: '17 GB' },
    { id: 'llama3.3:70b', label: 'llama3.3:70b', hint: '43 GB' },
  ],
}

export const ENGINE_KIND_LABEL: Record<EngineOut['kind'], string> = {
  subscription: 'Uses your subscription',
  api: 'Pay per use',
  local: 'Runs on this computer',
}

export function engineById(id: EngineId): EngineOut {
  return ENGINES.find((e) => e.id === id) ?? ENGINES[0]
}

export function modelLabel(engine: EngineId, model: string): string {
  return MODELS[engine].find((m) => m.id === model)?.label ?? model
}
