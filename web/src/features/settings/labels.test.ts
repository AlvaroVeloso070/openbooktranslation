import { afterEach, describe, expect, it } from 'vitest'
import { useLocale } from '@/i18n'
import type { EngineOut } from '@/lib/api/types'
import { engineKind, HEALTH_TEXT, PRESET_NAME, presetName, SOURCE_TEXT } from './labels'

const engine = (id: string, subscription_based = false) => ({ id, subscription_based }) as EngineOut

afterEach(() => useLocale.setState({ locale: 'en' }))

describe('settings labels', () => {
  it('follow the interface language, keeping their keys and tones', () => {
    expect(HEALTH_TEXT.auth_required).toEqual({ label: 'Needs sign-in', tone: 'text-warn bg-warn/12' })
    expect(presetName('fast')).toBe('Quick')
    expect(SOURCE_TEXT.env).toBe('set by an environment variable')
    expect(engineKind(engine('ollama'))).toBe('Runs on this computer')

    useLocale.setState({ locale: 'pt' })
    expect(HEALTH_TEXT.auth_required).toEqual({ label: 'Precisa entrar', tone: 'text-warn bg-warn/12' })
    expect(HEALTH_TEXT.ok.label).toBe('Pronto')
    expect(PRESET_NAME.quality).toBe('Cuidadoso')
    expect(presetName('my-own')).toBe('my-own')
    expect(SOURCE_TEXT.default).toBe('o padrão')
    expect(engineKind(engine('claude-subscription', true))).toBe('Usa sua assinatura')

    useLocale.setState({ locale: 'es' })
    expect(HEALTH_TEXT.not_installed.label).toBe('No instalado')
    expect(Object.keys(HEALTH_TEXT)).toEqual(['ok', 'auth_required', 'not_installed', 'error'])
    expect(presetName('fast')).toBe('Rápido')
    expect(engineKind(engine('anthropic-api'))).toBe('Pago por uso')
    expect(engineKind(engine('fake'))).toBe('Para pruebas y demostraciones')
  })
})
