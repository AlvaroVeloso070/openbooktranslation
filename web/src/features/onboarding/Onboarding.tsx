/**
 * Opens the first-run assistant (E15-6) on the first start, while `onboarding_completed` is
 * false, and whenever it is reopened (`useUi().onboardingOpen`, from Settings → Engines or the
 * command palette). The assistant is a chunk of its own, loaded only then.
 */
import { lazy, Suspense, useEffect, useRef } from 'react'
import { useAppSettings } from '@/stores/appSettings'
import { useUi } from '@/stores/ui'

const OnboardingDialog = lazy(() => import('./OnboardingDialog'))

export function Onboarding() {
  const open = useUi((s) => s.onboardingOpen)
  const settings = useAppSettings((s) => s.settings)
  const status = useAppSettings((s) => s.status)
  const decided = useRef(false)

  useEffect(() => {
    void useAppSettings.getState().load()
  }, [])

  // Decide once, on the first answer: settings loaded later (a retry from a panel) open nothing.
  useEffect(() => {
    if (decided.current || (status !== 'ready' && status !== 'error')) return
    decided.current = true
    if (settings && !settings.onboarding_completed) useUi.getState().set({ onboardingOpen: true })
  }, [settings, status])

  if (!open) return null
  return (
    <Suspense fallback={null}>
      <OnboardingDialog />
    </Suspense>
  )
}
