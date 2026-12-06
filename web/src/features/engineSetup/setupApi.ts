/**
 * Calls of the engine setup routes (E15, ADR 0012): install a tool with the vendor's installer,
 * open the vendor's sign-in in a terminal window, start Ollama, download an Ollama model. They go through
 * `call()` like `api.*` (toast on failure unless `{ toast: false }`).
 *
 * The routes that change something (install, cancel, sign in, start, download) need the app's own
 * `Origin` header, which the browser sends with these same-origin requests. The event streams
 * are read with `EventSource` (see `taskStream.ts`).
 */
import { call, client, type CallOptions } from '@/lib/api/client'
import type { components } from '@/lib/api/schema'

type S = components['schemas']

export type InstallPlan = S['InstallPlanOut']
export type InstallRecipe = S['InstallRecipeOut']
export type Install = S['InstallOut']
export type InstallStatus = Install['status']
export type InstallLineEvent = S['InstallLineEvent']
export type InstallFinishedEvent = S['InstallFinishedEvent']
export type Login = S['LoginOut']
export type ModelPull = S['ModelPullOut']
export type PullProgressEvent = S['PullProgressEvent']
export type PullFinishedEvent = S['PullFinishedEvent']
export type RecommendedModel = S['RecommendedModelOut']
export type StartAnswer = S['StartOut']

const engine = (engineId: string) => ({ params: { path: { engine_id: engineId } } })
const enc = encodeURIComponent

export const setupApi = {
  installPlan: (engineId: string, o?: CallOptions) => call(() => client.GET('/api/engines/{engine_id}/install-plan', engine(engineId)), o),
  /** Run the plan's recipe (202): `running` (follow the events), or a terminal window for `terminal` recipes. */
  install: (engineId: string, recipeId: string, o?: CallOptions) =>
    call(() => client.POST('/api/engines/{engine_id}/install', { ...engine(engineId), body: { recipe_id: recipeId } }), o),
  /** The engine's latest install in this server run (404 `install_not_found`). */
  latestInstall: (engineId: string, o?: CallOptions) => call(() => client.GET('/api/engines/{engine_id}/install', engine(engineId)), o),
  cancelInstall: (engineId: string, o?: CallOptions) => call(() => client.DELETE('/api/engines/{engine_id}/install', engine(engineId)), o),
  /** Open the vendor's sign-in in a terminal window; the result comes from the engine's health. */
  login: (engineId: string, o?: CallOptions) => call(() => client.POST('/api/engines/{engine_id}/login', engine(engineId)), o),
  /** Start Ollama when it is installed but not running (`can_start` in its health); poll the health for the result. */
  start: (engineId: string, o?: CallOptions) => call(() => client.POST('/api/engines/{engine_id}/start', engine(engineId)), o),
  recommendedModel: (o?: CallOptions) => call(() => client.GET('/api/engines/ollama/models/recommended'), o),
  pullModel: (name: string, o?: CallOptions) => call(() => client.POST('/api/engines/ollama/models/pull', { body: { name } }), o),
  /** The latest model download in this server run (404 `pull_not_found`). */
  latestPull: (o?: CallOptions) => call(() => client.GET('/api/engines/ollama/models/pull'), o),
  cancelPull: (o?: CallOptions) => call(() => client.DELETE('/api/engines/ollama/models/pull'), o),
}

/** URL of an engine's install events (`line`, then `finished`). */
export const installEventsUrl = (engineId: string) => `/api/engines/${enc(engineId)}/install/events`
/** URL of the model download's events (`progress`, then `finished`). */
export const PULL_EVENTS_URL = '/api/engines/ollama/models/pull/events'

/** Engines whose vendor tool has a sign-in the app can open in a terminal window. */
export const SIGN_IN_ENGINES: ReadonlySet<string> = new Set(['claude-subscription', 'codex-cli', 'gemini-cli'])
