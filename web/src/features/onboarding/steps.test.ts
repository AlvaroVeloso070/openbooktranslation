import { describe, expect, it } from 'vitest'
import { applies, nextStep, preselect, type StepContext } from './steps'

const ctx = (o: Partial<StepContext> = {}): StepContext => ({ engine: 'claude-subscription', status: 'not_installed', updatesAnswered: false, ...o })

describe('assistant steps', () => {
  it('goes through install and sign-in only when they are needed', () => {
    expect(nextStep('welcome', ctx())).toBe('choose')
    expect(nextStep('choose', ctx())).toBe('install')
    expect(nextStep('install', ctx({ status: 'auth_required' }))).toBe('signin')
    expect(nextStep('choose', ctx({ status: 'auth_required' }))).toBe('signin')
    expect(nextStep('choose', ctx({ engine: 'ollama', status: 'error' }))).toBe('signin')
    expect(nextStep('choose', ctx({ status: 'ok' }))).toBe('updates')
    expect(nextStep('signin', ctx({ status: 'ok' }))).toBe('updates')
    expect(nextStep('updates', ctx())).toBe('done')
  })

  it('passes over what does not apply', () => {
    // Install skipped: nothing to sign in to yet.
    expect(nextStep('install', ctx({ status: 'not_installed' }))).toBe('updates')
    // No engine chosen.
    expect(nextStep('choose', ctx({ engine: null }))).toBe('updates')
    // The update question was answered before.
    expect(nextStep('choose', ctx({ status: 'ok', updatesAnswered: true }))).toBe('done')
    expect(nextStep('done', ctx())).toBe('done')
    expect(applies('welcome', ctx())).toBe(true)
    expect(applies('signin', ctx({ status: null }))).toBe(true)
  })

  it('preselects the default engine when it is ready, else the first ready one', () => {
    expect(preselect({ 'claude-subscription': 'not_installed', ollama: 'ok', 'anthropic-api': 'ok' }, null)).toBe('ollama')
    expect(preselect({ ollama: 'ok', 'anthropic-api': 'ok' }, 'anthropic-api')).toBe('anthropic-api')
    expect(preselect({ ollama: 'ok', fake: 'ok' }, 'fake')).toBe('ollama')
    expect(preselect({ ollama: 'error', 'codex-cli': null }, 'codex-cli')).toBeNull()
  })
})
