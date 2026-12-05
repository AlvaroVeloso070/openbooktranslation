/**
 * App-wide settings. In the prototype they live in localStorage; the real app would read and write
 * them through a PROPOSED `GET/PUT /api/settings` (today only `settings.yaml`, no endpoint).
 *
 * API keys are never kept here: the backend would hand the key to the OS keychain (keyring) and
 * the UI would only ever see where it is stored and its last four characters.
 */
import { create } from 'zustand'
import { persist } from 'zustand/middleware'
import type { Effort, EngineId, HealthStatus } from '@/api/types'

export type ThemeMode = 'dark' | 'light' | 'system'
export type Accent = 'violet' | 'blue' | 'teal' | 'green' | 'amber' | 'rose'
export type Scale = 'small' | 'medium' | 'large'
export type Device = 'generic' | 'kindle' | 'kobo'

/** How the preview lays out and sets the book. */
export interface ReaderPrefs {
  fontSize: number
  typeface: 'publisher' | 'serif' | 'sans'
  lineHeight: number
  margin: 'narrow' | 'normal' | 'wide'
  /** One centred page, or two pages side by side. */
  spread: 'single' | 'double'
}

export interface StoredKey {
  last4: string
  savedAt: string
  /** Where the OS keeps it, as the backend would report it. */
  backend: string
}

export interface SettingsState {
  theme: ThemeMode
  accent: Accent
  scale: Scale
  reduceMotion: boolean
  defaults: {
    targetLanguage: string
    engine: EngineId
    model: string
    effort: Effort
    concurrency: number
    preset: 'fast' | 'quality'
    chunkTokens: number
    contextBlocks: number
  }
  quality: {
    analyze: boolean
    checks: boolean
    llmReview: boolean
    llmScope: 'findings' | 'all'
  }
  ereader: {
    device: Device
    pageNumbers: boolean
    charsPerPage: number
  }
  advanced: {
    dataDir: string
    port: number
    logLevel: 'debug' | 'info' | 'warning' | 'error'
    openBrowser: boolean
  }
  reader: ReaderPrefs
  anthropicKey: StoredKey | null
  ollamaHost: string
  /** Simulated results of each engine's health check. */
  health: Record<EngineId, HealthStatus>
  set: (patch: Partial<Omit<SettingsState, 'set' | 'patch'>>) => void
  patch: <K extends 'defaults' | 'quality' | 'ereader' | 'advanced' | 'reader'>(key: K, value: Partial<SettingsState[K]>) => void
}

export const useSettings = create<SettingsState>()(
  persist(
    (set) => ({
      theme: 'dark',
      accent: 'violet',
      scale: 'medium',
      reduceMotion: false,
      defaults: {
        targetLanguage: 'pt-BR',
        engine: 'claude-subscription',
        model: 'claude-opus-5-5',
        effort: 'medium',
        concurrency: 4,
        preset: 'quality',
        chunkTokens: 1200,
        contextBlocks: 6,
      },
      quality: { analyze: true, checks: true, llmReview: true, llmScope: 'findings' },
      ereader: { device: 'generic', pageNumbers: true, charsPerPage: 1850 },
      advanced: { dataDir: '~/.local/share/openbooktranslation', port: 8765, logLevel: 'info', openBrowser: true },
      reader: { fontSize: 100, typeface: 'serif', lineHeight: 1.6, margin: 'normal', spread: 'single' },
      anthropicKey: null,
      ollamaHost: 'http://127.0.0.1:11434',
      health: {
        'claude-subscription': 'ok',
        'anthropic-api': 'auth_required',
        'codex-cli': 'not_installed',
        'gemini-cli': 'ok',
        ollama: 'ok',
      },
      set: (patch) => set(patch),
      patch: (key, value) => set((s) => ({ [key]: { ...s[key], ...value } }) as Partial<SettingsState>),
    }),
    { name: 'obt.prototype.settings', version: 1 },
  ),
)

export function engineReady(health: HealthStatus): boolean {
  return health === 'ok'
}
