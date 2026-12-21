// Sample E12 settings, engines and credential objects for the settings window's tests, and the
// E15 engine setup answers (health, install plans, installs).
import type { Install, InstallPlan, InstallRecipe } from '@/features/engineSetup/setupApi'
import type { CredentialStatus, SettingsIn, SettingsOut } from '@/features/settings/settingsApi'
import type { EngineHealthOut, EngineOut, HealthStatus, ModelList } from '@/lib/api/types'
import { config } from './fixtures'

/** An engine health answer. */
export function healthOut(engine: string, status: HealthStatus, message: string | null = null, hint: string | null = null, canStart = false): EngineHealthOut {
  return { engine, status, message, hint, can_start: canStart, checked_at: '2026-12-05T10:00:00Z', cached: false }
}

export function recipe(overrides: Partial<InstallRecipe> = {}): InstallRecipe {
  return {
    id: 'claude-subscription.linux.script',
    engine_id: 'claude-subscription',
    tool: 'claude',
    vendor: 'Anthropic',
    os: 'linux',
    method: 'script',
    command: "bash -c 'curl -fsSL https://claude.ai/install.sh | bash'",
    documented_command: 'curl -fsSL https://claude.ai/install.sh | bash',
    requires: ['bash', 'curl'],
    mode: 'background',
    source_url: 'https://docs.anthropic.com/en/docs/claude-code/setup',
    note: null,
    ...overrides,
  }
}

export function installPlan(overrides: Partial<InstallPlan> = {}): InstallPlan {
  return {
    engine: 'claude-subscription',
    status: 'recipe',
    recipe: recipe(),
    next_recipe: null,
    manual_url: null,
    message: 'Installs claude with the Anthropic installer.',
    simulated: false,
    ...overrides,
  }
}

export function installOut(overrides: Partial<Install> = {}): Install {
  return {
    id: 'i1',
    engine: 'claude-subscription',
    recipe: recipe(),
    status: 'running',
    exit_code: null,
    message: null,
    tool_path: null,
    terminal: null,
    started_at: '2026-12-05T10:00:00Z',
    finished_at: null,
    ...overrides,
  }
}

export function settingsOut(overrides: Partial<SettingsOut> = {}): SettingsOut {
  return {
    default_engine: null,
    default_model: null,
    default_target_language: null,
    default_preset: null,
    max_upload_mb: 200,
    log_level: 'INFO',
    pipeline_defaults: {},
    engines: {},
    // Most tests are not about the first-run assistant (E15-6), which opens while this is false.
    onboarding_completed: true,
    window: 'app',
    overridden: [],
    data_dir: { value: '/home/reader/.local/share/openbooktranslation', source: 'default' },
    host: { value: '127.0.0.1', source: 'default' },
    port: { value: 8765, source: 'flag' },
    restart_required: false,
    ...overrides,
  }
}

const caps = (o: Partial<EngineOut['capabilities']> = {}): EngineOut['capabilities'] => ({
  structured_output: true,
  reports_usage: true,
  supports_effort: true,
  subscription_based: false,
  review_scope: 'findings',
  ...o,
})

export const ENGINES: EngineOut[] = [
  {
    id: 'claude-subscription',
    display_name: 'Claude (your subscription)',
    subscription_based: true,
    setup_hint: 'Install Claude Code so that `claude` is on your PATH, then run `claude` and `/login`.',
    capabilities: caps({ subscription_based: true }),
    cli_name: 'claude',
    configured: true,
  },
  {
    id: 'anthropic-api',
    display_name: 'Anthropic API',
    subscription_based: false,
    setup_hint: 'Save your Anthropic API key in the settings, set ANTHROPIC_API_KEY, or run `ant auth login`.',
    capabilities: caps(),
    configured: true,
  },
  {
    id: 'ollama',
    display_name: 'Ollama (local models)',
    subscription_based: false,
    setup_hint: 'Install and start Ollama, then pull a model.',
    capabilities: caps({ supports_effort: false, review_scope: 'all' }),
    // Installed, not running (its models say so).
    configured: true,
  },
  { id: 'fake', display_name: 'Fake (testing)', subscription_based: false, setup_hint: 'No setup needed.', capabilities: caps(), configured: false },
]

const CLAUDE_MODELS = [
  { id: 'claude-opus-5-5', display_name: 'Claude Opus 5.5', default: true },
  { id: 'claude-sonnet-5-5', display_name: 'Claude Sonnet 5.5', default: false },
]

export function models(engine: string): ModelList {
  if (engine === 'ollama') return { engine, models: [], unavailable_reason: 'Ollama is not running at http://127.0.0.1:11434.' }
  if (engine === 'fake') return { engine, models: [{ id: 'fake', display_name: 'Fake model', default: true }], unavailable_reason: null }
  return { engine, models: CLAUDE_MODELS, unavailable_reason: null }
}

export function credential(overrides: Partial<CredentialStatus> = {}): CredentialStatus {
  return { source: 'sdk', stored: false, last4: null, keychain_available: true, backend: 'Secret Service', ...overrides }
}

/** The routes every settings panel reads, answered from `state` (change it to change the answers). */
export function settingsRoutes(state: { settings: SettingsOut }) {
  return {
    'GET /api/settings': () => state.settings,
    'GET /api/presets': [
      { name: 'fast', config: config({ engine: { id: 'claude-subscription', model: 'claude-opus-5-5', effort: 'low', concurrency: 1 } }) },
      {
        name: 'quality',
        config: config({
          engine: { id: 'claude-subscription', model: 'claude-opus-5-5', effort: 'high', concurrency: 1 },
          stages: {
            ...config().stages,
            analyze: { ...config().stages.analyze, enabled: true },
            review: { ...config().stages.review, enabled: true, llm_pass: true },
          },
        }),
      },
    ],
    'GET /api/schema/pipeline': {
      $defs: {
        EngineConfig: { properties: { concurrency: { type: 'integer', minimum: 1, maximum: 16 } } },
        TranslateStage: { properties: { chunk_tokens: { type: 'integer', minimum: 1, maximum: 200000 }, context: { $ref: '#/$defs/ContextConfig' } } },
        ContextConfig: { properties: { previous_blocks: { type: 'integer', minimum: 0, maximum: 50 } } },
        StagesConfig: { properties: { translate: { $ref: '#/$defs/TranslateStage' } } },
      },
      properties: { engine: { $ref: '#/$defs/EngineConfig' }, stages: { $ref: '#/$defs/StagesConfig' } },
    },
    'GET /api/engines': ENGINES,
    'GET /api/engines/claude-subscription/models': models('claude-subscription'),
    'GET /api/engines/anthropic-api/models': models('anthropic-api'),
    'GET /api/engines/ollama/models': models('ollama'),
    'GET /api/engines/fake/models': models('fake'),
    'PUT /api/settings': async (request: Request) => {
      const { engines, ...body } = (await request.json()) as SettingsIn
      state.settings = { ...state.settings, ...body } as SettingsOut
      if (engines !== undefined) {
        // Merged by engine id, as the server does; null drops an engine's settings.
        const merged = { ...(engines === null ? {} : state.settings.engines) }
        for (const [id, entry] of Object.entries(engines ?? {})) {
          if (entry?.cli_path) merged[id] = { cli_path: entry.cli_path }
          else delete merged[id]
        }
        state.settings = { ...state.settings, engines: merged }
      }
      return state.settings
    },
  }
}
