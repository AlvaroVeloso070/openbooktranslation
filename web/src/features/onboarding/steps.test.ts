import { describe, expect, it } from 'vitest'
import { LOCALES, messagesFor } from '@/i18n'
import { applies, CHOICES, nextStep, preselect, STEPS, type StepContext } from './steps'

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

  it('has a name for every step and words for every card, in each language', () => {
    for (const locale of LOCALES) {
      const words = messagesFor(locale).onboarding
      for (const step of STEPS) expect(words.steps[step.id], `${locale} ${step.id}`).toMatch(/\S/)
      for (const choice of CHOICES) {
        expect(words.choices[choice.engine].title, `${locale} ${choice.engine}`).toMatch(/\S/)
        expect(words.choices[choice.engine].text, `${locale} ${choice.engine}`).toMatch(/\S/)
      }
    }
    expect(messagesFor('pt').onboarding.steps.signin).toBe('Entrar')
    expect(messagesFor('es').onboarding.choices.ollama.title).toBe('Gratis y sin conexión')
    expect(messagesFor('en').onboarding.choices['anthropic-api'].title).toBe('An Anthropic API key')
  })

  it('preselects the default engine when it is ready, else the first ready one', () => {
    expect(preselect({ 'claude-subscription': 'not_installed', ollama: 'ok', 'anthropic-api': 'ok' }, null)).toBe('ollama')
    expect(preselect({ ollama: 'ok', 'anthropic-api': 'ok' }, 'anthropic-api')).toBe('anthropic-api')
    expect(preselect({ ollama: 'ok', fake: 'ok' }, 'fake')).toBe('ollama')
    expect(preselect({ ollama: 'error', 'codex-cli': null }, 'codex-cli')).toBeNull()
  })
})
