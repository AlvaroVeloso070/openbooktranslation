/**
 * Calls of the E14 system endpoints: quit the app, and the opt-in update check (ADR 0011).
 *
 * `update()` asks PyPI only when `check` is true (the user clicked "Check now") or when the user
 * turned automatic checks on and the last one is a day old; otherwise the server answers with
 * what it knows, without any network request.
 */
import { call, client, type CallOptions } from '@/lib/api/client'
import type { components } from '@/lib/api/schema'

type S = components['schemas']

export type UpdateOut = S['UpdateOut']
export type UpdateOutcome = S['UpdateOutcomeOut']
export type InstallMethod = UpdateOut['method']

export const systemApi = {
  /** Stop the local server (202); it exits a moment later. */
  quit: (o?: CallOptions) => call(() => client.POST('/api/system/quit'), o),
  update: (check = false, o?: CallOptions) => call(() => client.GET('/api/system/update', { params: { query: check ? { check: true } : {} } }), o),
  /** Start the update helper, which installs the new version and reopens the app; the server stops. */
  applyUpdate: (o?: CallOptions) => call(() => client.POST('/api/system/update/apply'), o),
}

/** What the update check sends, as the About panel and the first-run assistant say it (ADR 0011). */
export const UPDATE_PRIVACY =
  'The app asks PyPI (pypi.org) for the newest version at most once a day. It sends no identifier and nothing about you or your books.'
