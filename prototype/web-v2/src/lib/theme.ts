import { useLayoutEffect, useSyncExternalStore } from 'react'
import { flushSync } from 'react-dom'
import { useSettings, type ThemeMode } from '@/stores/settings'

const media = () => window.matchMedia('(prefers-color-scheme: dark)')

function subscribe(cb: () => void) {
  const m = media()
  m.addEventListener('change', cb)
  return () => m.removeEventListener('change', cb)
}

export function useSystemDark(): boolean {
  return useSyncExternalStore(subscribe, () => media().matches)
}

export function useResolvedTheme(): 'dark' | 'light' {
  const mode = useSettings((s) => s.theme)
  const systemDark = useSystemDark()
  return mode === 'system' ? (systemDark ? 'dark' : 'light') : mode
}

/** Keeps <html> in step with the theme, accent and UI size settings. */
export function useApplyTheme(): void {
  const resolved = useResolvedTheme()
  const accent = useSettings((s) => s.accent)
  const scale = useSettings((s) => s.scale)
  useLayoutEffect(() => {
    const root = document.documentElement
    root.classList.toggle('dark', resolved === 'dark')
    root.style.colorScheme = resolved
    root.dataset.accent = accent
    root.dataset.scale = scale
  }, [resolved, accent, scale])
}

/** Change the theme with a short crossfade where the browser supports view transitions. */
export function switchTheme(mode: ThemeMode): void {
  const apply = () => flushSync(() => useSettings.getState().set({ theme: mode }))
  const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches
  if (!document.startViewTransition || reduced) return apply()
  document.startViewTransition(apply)
}

/** Colours the book reader's pages use for each theme (the iframe cannot read our CSS). */
export const READER_COLORS = {
  dark: { bg: '#262624', fg: '#cfccc5', muted: '#8d8a83', link: '#b7a6e6' },
  light: { bg: '#f7f4ee', fg: '#423f39', muted: '#8a857b', link: '#6b55b5' },
} as const
