import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mockApi, resetStores } from '@/lib/testing/app'
import { jsonResponse } from '@/lib/testing/fixtures'
import { ENGINES, models } from '@/lib/testing/settings'
import type { EngineHealthOut, EngineOut } from '@/lib/api/types'
import { engineListed, engineReady, engineState, HEALTH_TTL_MS, type HealthEntry, modelName, useEngines } from './engines'

const ok = { engine: 'anthropic-api', status: 'ok', message: null, hint: null, checked_at: '2026-12-05T10:00:00Z', cached: false }

function serve(health: unknown = ok) {
  return mockApi({
    'GET /api/engines': ENGINES,
    'GET /api/engines/claude-subscription/models': models('claude-subscription'),
    'GET /api/engines/anthropic-api/models': models('anthropic-api'),
    'GET /api/engines/ollama/models': models('ollama'),
    'GET /api/engines/fake/models': models('fake'),
    'GET /api/engines/anthropic-api/health': health,
  })
}

beforeEach(() => resetStores())
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

describe('engines store', () => {
  it('fetches the list and each engine’s models once, sharing requests on their way', async () => {
    const server = serve()
    await Promise.all([useEngines.getState().loadAll(), useEngines.getState().loadAll(), useEngines.getState().loadModels('ollama')])
    await useEngines.getState().loadAll()
    expect(server.calls('GET /api/engines')).toHaveLength(1)
    expect(server.calls('GET /api/engines/ollama/models')).toHaveLength(1)
    expect(useEngines.getState().engines.map((e) => e.id)).toEqual(ENGINES.map((e) => e.id))
    expect(modelName(useEngines.getState().models['claude-subscription'], 'claude-opus-5-5')).toBe('Claude Opus 5.5')
    expect(modelName(useEngines.getState().models['claude-subscription'], 'custom')).toBe('custom')
  })

  it('checks health on demand, reusing a recent result only when asked to', async () => {
    vi.useFakeTimers({ toFake: ['Date'], now: new Date('2026-12-05T10:00:00Z') })
    const server = serve()
    const check = (maxAge?: number) => useEngines.getState().check('anthropic-api', maxAge)
    await Promise.all([check(), check()])
    expect(server.calls('GET /api/engines/anthropic-api/health')).toHaveLength(1)
    expect(useEngines.getState().health['anthropic-api']).toMatchObject({ checking: false, failed: false, result: { status: 'ok' } })

    await check(HEALTH_TTL_MS)
    expect(server.calls('GET /api/engines/anthropic-api/health')).toHaveLength(1)
    await check()
    expect(server.calls('GET /api/engines/anthropic-api/health')).toHaveLength(2)
    vi.setSystemTime(Date.now() + HEALTH_TTL_MS + 1)
    await check(HEALTH_TTL_MS)
    expect(server.calls('GET /api/engines/anthropic-api/health')).toHaveLength(3)

    // A fresh check asks the server to skip its cache too.
    await useEngines.getState().check('anthropic-api', 0, true)
    const asked = server.calls('GET /api/engines/anthropic-api/health').map((r) => new URL(r.url).search)
    expect(asked).toEqual(['', '', '', '?fresh=true'])

    useEngines.getState().forget('anthropic-api')
    expect(useEngines.getState().health['anthropic-api']).toBeUndefined()
  })

  it('keeps a check that could not run as an error result; it counts as ready only for a configured engine', async () => {
    serve(() => jsonResponse(500, { error: { code: 'internal', message: 'Boom', hint: 'Look at the server log.' } }))
    expect(await useEngines.getState().check('anthropic-api')).toBeNull()
    const entry = useEngines.getState().health['anthropic-api']
    expect(entry).toMatchObject({ failed: true, result: { status: 'error', message: 'Boom', hint: 'Look at the server log.' } })
    expect(engineReady(engineOf(true), entry)).toBe(true)
    expect(engineReady(engineOf(false), entry)).toBe(false)
    expect(engineState(engineOf(null), entry)).toBe('unavailable')
    expect(engineListed(engineOf(false), entry, false)).toBe(false)
    expect(engineListed(engineOf(false), entry, true)).toBe(true)
  })

  it('refetches the list for its configured flags, keeping the old one when that fails', async () => {
    let configured = false
    let fail = false
    const server = mockApi({
      'GET /api/engines': () => (fail ? jsonResponse(500, { error: { code: 'internal', message: 'Boom' } }) : [{ ...ENGINES[0], configured }]),
    })
    await useEngines.getState().refresh() // before the first load: loads
    expect(useEngines.getState().engines[0].configured).toBe(false)
    configured = true
    await Promise.all([useEngines.getState().refresh(), useEngines.getState().refresh()])
    expect(server.calls('GET /api/engines')).toHaveLength(2)
    expect(useEngines.getState().engines[0].configured).toBe(true)
    fail = true
    await useEngines.getState().refresh()
    expect(useEngines.getState().engines[0].configured).toBe(true)
    expect(useEngines.getState().status).toBe('ready')
  })
})

const engineOf = (configured: boolean | null | undefined): EngineOut => ({ ...ENGINES[1], configured })
const entryOf = (status: EngineHealthOut['status'] | null, extra: Partial<EngineHealthOut> = {}): HealthEntry => ({
  result: status === null ? null : ({ ...ok, status, ...extra } as EngineHealthOut),
  checking: status === null,
  at: status === null ? 0 : 1,
  failed: false,
})

describe('engine readiness', () => {
  it('lists configured engines from the first render, before any check', () => {
    expect(engineState(engineOf(true), undefined)).toBe('ready')
    expect(engineState(engineOf(true), entryOf(null))).toBe('ready')
    expect(engineListed(engineOf(true), undefined, false)).toBe(true)
  })

  it('never lists an engine that is not configured unless a check finds it ready', () => {
    expect(engineState(engineOf(false), undefined)).toBe('unavailable')
    expect(engineListed(engineOf(false), undefined, false)).toBe(false)
    expect(engineListed(engineOf(false), entryOf(null), false)).toBe(false)
    expect(engineListed(engineOf(false), entryOf('not_installed'), false)).toBe(false)
    // A setup the server cannot see (an `ant auth login` profile) still shows once it answers ok.
    expect(engineState(engineOf(false), entryOf('ok'))).toBe('ready')
    // The book's own engine stays, and so does an Ollama that can be started.
    expect(engineListed(engineOf(false), undefined, true)).toBe(true)
    expect(engineListed(engineOf(false), entryOf('error', { can_start: true }), false)).toBe(true)
  })

  it('shows an engine the server cannot tell about as pending until its check answers', () => {
    for (const configured of [null, undefined]) {
      expect(engineState(engineOf(configured), undefined)).toBe('pending')
      expect(engineState(engineOf(configured), entryOf(null))).toBe('pending')
      expect(engineListed(engineOf(configured), undefined, false)).toBe(true)
      expect(engineReady(engineOf(configured), undefined)).toBe(false)
      expect(engineState(engineOf(configured), entryOf('ok'))).toBe('ready')
      expect(engineState(engineOf(configured), entryOf('auth_required'))).toBe('unavailable')
    }
  })

  it('lets a health check refine a configured engine', () => {
    expect(engineState(engineOf(true), entryOf('auth_required'))).toBe('unavailable')
    expect(engineListed(engineOf(true), entryOf('auth_required'), false)).toBe(false)
    expect(engineReady(engineOf(true), entryOf('ok'))).toBe(true)
  })
})
