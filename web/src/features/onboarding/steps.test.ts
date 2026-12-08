import { describe, expect, it } from 'vitest'
import { LOCALES, messagesFor } from '@/i18n'
import { applies, CHOICES, MEANING_CHOICES, nextStep, preselect, STEPS, suggestMeaning, type StepContext } from './steps'

const ctx = (o: Partial<StepContext> = {}): StepContext => ({ engine: 'claude-subscription', status: 'not_installed', updatesAnswered: false, ...o })

describe('assistant steps', () => {
  it('goes through install and sign-in only when they are needed', () => {
    expect(nextStep('welcome', ctx())).toBe('choose')
    expect(nextStep('choose', ctx())).toBe('install')
    expect(nextStep('install', ctx({ status: 'auth_required' }))).toBe('signin')
    expect(nextStep('choose', ctx({ status: 'auth_required' }))).toBe('signin')
    expect(nextStep('choose', ctx({ engine: 'ollama', status: 'error' }))).toBe('signin')
    expect(nextStep('choose', ctx({ status: 'ok' }))).toBe('meaning')
    expect(nextStep('signin', ctx({ status: 'ok' }))).toBe('meaning')
    expect(nextStep('meaning', ctx({ status: 'ok' }))).toBe('updates')
    expect(nextStep('updates', ctx())).toBe('done')
  })

  it('passes over what does not apply', () => {
    // Install skipped: nothing to sign in to yet, but the meaning checks still apply.
    expect(nextStep('install', ctx({ status: 'not_installed' }))).toBe('meaning')
    // No engine chosen: no meaning checks either.
    expect(nextStep('choose', ctx({ engine: null }))).toBe('updates')
    expect(applies('meaning', ctx({ engine: null }))).toBe(false)
    // The update question was answered before.
    expect(nextStep('meaning', ctx({ status: 'ok', updatesAnswered: true }))).toBe('done')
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
      for (const choice of MEANING_CHOICES) expect(words.meaning.choices[choice].title, `${locale} ${choice}`).toMatch(/\S/)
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

describe('meaning checks step', () => {
  const here = (o: Partial<{ extra_installed: boolean; ollama_models: string[] | null }> = {}) => ({
    extra_installed: false,
    ollama_default: 'bge-m3',
    ollama_models: [] as string[] | null,
    ...o,
  })

  it('keeps what new books already use, else suggests what is ready here', () => {
    expect(suggestMeaning('ollama', here({ extra_installed: true }))).toBe('ollama')
    expect(suggestMeaning('none', null)).toBe('none')
    expect(suggestMeaning(undefined, here({ extra_installed: true }))).toBe('onnx')
    expect(suggestMeaning(undefined, here({ ollama_models: ['bge-m3:latest'] }))).toBe('ollama')
    expect(suggestMeaning(undefined, here({ ollama_models: null }))).toBeNull()
    expect(suggestMeaning(undefined, null)).toBeNull()
  })
})
