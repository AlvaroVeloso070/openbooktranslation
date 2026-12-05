/**
 * Calls and types of the E12 endpoints the settings window uses: app settings, engine models and
 * the Anthropic API key (ADR 0010). They go through `call()` like `api.*` (toast on failure unless
 * `{ toast: false }`), and live here so the shared client module stays as it is.
 *
 * The API key is passed straight from the caller to the request body: it is never kept here.
 */
import { call, client, type CallOptions } from '@/lib/api/client'
import type { components } from '@/lib/api/schema'

type S = components['schemas']

export type SettingsOut = S['SettingsOut']
export type SettingsIn = S['SettingsIn']
export type SettingSource = S['TextSetting']['source']
export type LogLevel = SettingsOut['log_level']
export type CredentialStatus = S['CredentialStatus']
export type ModelInfo = S['ModelInfo']
export type ModelList = S['ModelList']
export type EreaderConfig = S['EreaderConfig']
/** A JSON object, as `pipeline_defaults` and the pipeline schema are typed. */
export type JsonObject = { [key: string]: unknown }

const engine = (engineId: string) => ({ params: { path: { engine_id: engineId } } })

export const settingsApi = {
  settings: (o?: CallOptions) => call(() => client.GET('/api/settings'), o),
  saveSettings: (body: SettingsIn, o?: CallOptions) => call(() => client.PUT('/api/settings', { body }), o),
  pipelineSchema: (o?: CallOptions) => call(() => client.GET('/api/schema/pipeline'), o) as Promise<JsonObject>,
  models: (engineId: string, o?: CallOptions) => call(() => client.GET('/api/engines/{engine_id}/models', engine(engineId)), o),
  credential: (engineId: string, o?: CallOptions) => call(() => client.GET('/api/engines/{engine_id}/credential', engine(engineId)), o),
  /** Save an API key in the OS keychain (204). The caller must drop the key right after. */
  saveKey: (engineId: string, key: string, o?: CallOptions) =>
    call(() => client.PUT('/api/engines/{engine_id}/key', { ...engine(engineId), body: { key } }), o),
  deleteKey: (engineId: string, o?: CallOptions) => call(() => client.DELETE('/api/engines/{engine_id}/key', engine(engineId)), o),
}
