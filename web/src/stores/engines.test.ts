import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mockApi, resetStores } from '@/lib/testing/app'
import { jsonResponse } from '@/lib/testing/fixtures'
import { ENGINES, models } from '@/lib/testing/settings'
import { engineReady, HEALTH_TTL_MS, modelName, useEngines } from './engines'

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

  it('keeps a check that could not run as an error result, without disabling the engine in the select', async () => {
    serve(() => jsonResponse(500, { error: { code: 'internal', message: 'Boom', hint: 'Look at the server log.' } }))
    expect(await useEngines.getState().check('anthropic-api')).toBeNull()
    const entry = useEngines.getState().health['anthropic-api']
    expect(entry).toMatchObject({ failed: true, result: { status: 'error', message: 'Boom', hint: 'Look at the server log.' } })
    expect(engineReady(entry)).toBe(true)
    expect(engineReady({ result: { ...ok, status: 'auth_required' } as never, checking: false, at: 1, failed: false })).toBe(false)
    expect(engineReady(undefined)).toBe(true)
  })
})
