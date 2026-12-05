import { useLayoutEffect, useSyncExternalStore } from 'react'
import { flushSync } from 'react-dom'
import { useAppearance, type ThemeMode } from '@/stores/appearance'

const DARK_QUERY = '(prefers-color-scheme: dark)'

function subscribe(cb: () => void) {
  const m = window.matchMedia(DARK_QUERY)
  m.addEventListener('change', cb)
  return () => m.removeEventListener('change', cb)
}

export function useSystemDark(): boolean {
  return useSyncExternalStore(subscribe, () => window.matchMedia(DARK_QUERY).matches)
}

export function resolveTheme(mode: ThemeMode, systemDark: boolean): 'dark' | 'light' {
  return mode === 'system' ? (systemDark ? 'dark' : 'light') : mode
}

export function useResolvedTheme(): 'dark' | 'light' {
  const mode = useAppearance((s) => s.theme)
  return resolveTheme(mode, useSystemDark())
}

/** Keeps <html> in step with the theme, accent and interface size. */
export function useApplyTheme(): void {
  const resolved = useResolvedTheme()
  const accent = useAppearance((s) => s.accent)
  const scale = useAppearance((s) => s.scale)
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
  const apply = () => flushSync(() => useAppearance.getState().set({ theme: mode }))
  const { reduceMotion } = useAppearance.getState()
  const reduced = reduceMotion || window.matchMedia('(prefers-reduced-motion: reduce)').matches
  if (!document.startViewTransition || reduced) return apply()
  document.startViewTransition(apply)
}

/** Colours the book reader's pages use for each theme (the iframe cannot read our CSS). */
export const READER_COLORS = {
  dark: { bg: '#262624', fg: '#cfccc5', muted: '#8d8a83', link: '#b7a6e6' },
  light: { bg: '#f7f4ee', fg: '#423f39', muted: '#8a857b', link: '#6b55b5' },
} as const
