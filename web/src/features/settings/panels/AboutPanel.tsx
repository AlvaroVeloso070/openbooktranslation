import { BookOpenCheck, Loader2, RefreshCw } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Button } from '@/components/ui/button'
import { Switch } from '@/components/ui/switch'
import { isTranslating } from '@/features/system/quit'
import { systemApi, UPDATE_PRIVACY, type UpdateOut } from '@/features/system/systemApi'
import type { ApiError } from '@/lib/api/client'
import { formatRelative } from '@/lib/format'
import { useAppSettings } from '@/stores/appSettings'
import { useLibrary } from '@/stores/library'
import { useServer } from '@/stores/server'
import { useUi } from '@/stores/ui'
import { Alert, Cmd, Group, Row } from '../parts'

const PRIVACY = UPDATE_PRIVACY

/**
 * The update part of About (E14-4, ADR 0011): nothing is checked until the user says so. The
 * first-run assistant asks the question (E15-6); About asks it only while it has no answer (an
 * install from before the assistant, or a skipped question), and otherwise shows the switch.
 */
function Updates() {
  const [status, setStatus] = useState<UpdateOut | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [checking, setChecking] = useState(false)
  const [saving, setSaving] = useState(false)
  const [applying, setApplying] = useState(false)
  const translating = useLibrary(isTranslating)

  const refresh = async (check: boolean) => {
    try {
      setStatus(await systemApi.update(check, { toast: false }))
      setLoadError(null)
    } catch (e) {
      setLoadError((e as ApiError).message)
    }
  }

  useEffect(() => {
    let live = true
    systemApi.update(false, { toast: false }).then(
      (s) => live && setStatus(s),
      (e: ApiError) => live && setLoadError(e.message),
    )
    return () => {
      live = false
    }
  }, [])

  const checkNow = async () => {
    setChecking(true)
    await refresh(true)
    setChecking(false)
  }

  const setAuto = async (auto: boolean) => {
    setSaving(true)
    try {
      await useAppSettings.getState().save({ updates: { auto } })
      // With automatic checks just turned on, this asks PyPI if the last check is a day old.
      await refresh(false)
    } catch (e) {
      setLoadError((e as ApiError).message)
    } finally {
      setSaving(false)
    }
  }

  const apply = async () => {
    if (!status) return
    setApplying(true)
    try {
      await systemApi.applyUpdate()
      useUi.getState().set({ stopped: { reason: 'update', version: status.latest }, settingsOpen: false })
    } catch {
      // The client has shown the server's message.
    } finally {
      setApplying(false)
    }
  }

  if (!status)
    return loadError ? (
      <Alert>The update status could not be loaded. {loadError}</Alert>
    ) : (
      <div className="grid place-items-center py-6 text-muted-foreground" role="status">
        <Loader2 className="size-4 animate-spin" aria-label="Loading the update status" />
      </div>
    )

  const lastCheck = status.last_check ? `Last checked ${formatRelative(status.last_check)}.` : 'Not checked yet.'

  return (
    <div className="space-y-3 text-left">
      {status.auto === null ? (
        <div className="rounded-xl border border-border bg-card/50 px-4 py-3" role="group" aria-label="Automatic update checks">
          <p className="text-[0.92rem]">Check for updates automatically?</p>
          <p className="mt-0.5 text-[0.8rem] leading-relaxed text-muted-foreground">{PRIVACY} Nothing is checked until you choose.</p>
          <div className="mt-3 flex gap-2">
            <Button size="sm" onClick={() => void setAuto(true)} disabled={saving}>
              Yes, check daily
            </Button>
            <Button size="sm" variant="outline" onClick={() => void setAuto(false)} disabled={saving}>
              No, only when I ask
            </Button>
          </div>
        </div>
      ) : (
        <Group>
          <Row label="Check for updates automatically" htmlFor="updates-auto" hint={PRIVACY}>
            <Switch id="updates-auto" checked={status.auto} disabled={saving} onCheckedChange={(v) => void setAuto(v)} />
          </Row>
        </Group>
      )}

      <div className="flex items-center justify-between gap-4">
        <p className="text-[0.85rem] text-muted-foreground" role="status">
          {status.latest ? `Version ${status.latest} is available.` : status.checked && !status.error ? 'You have the latest version.' : lastCheck}
        </p>
        <Button size="sm" variant="outline" onClick={() => void checkNow()} disabled={checking}>
          {checking ? <Loader2 className="animate-spin" /> : <RefreshCw />} Check now
        </Button>
      </div>

      {status.error && <Alert tone="warn">Could not check for updates: {status.error}</Alert>}
      {loadError && <Alert>{loadError}</Alert>}

      {status.latest &&
        (status.can_apply ? (
          <div className="flex items-center justify-between gap-4 rounded-xl border border-primary/30 bg-primary/5 px-4 py-3">
            <p className="text-[0.85rem] leading-relaxed">
              {translating
                ? 'Pause the translation that is running (or let it finish) to update.'
                : 'The app closes, installs the new version and opens again in a new tab.'}
            </p>
            <Button size="sm" onClick={() => void apply()} disabled={applying || translating}>
              {applying && <Loader2 className="animate-spin" />} Update and restart
            </Button>
          </div>
        ) : (
          <Alert tone="info">
            This copy was not installed with the installer, so it cannot update itself. To update, run <Cmd>{status.command}</Cmd>
          </Alert>
        ))}
    </div>
  )
}

export function AboutPanel() {
  const health = useServer((s) => s.health)
  const offline = useServer((s) => s.offline)
  useEffect(() => {
    void useServer.getState().load()
  }, [])
  return (
    <div className="flex flex-col items-center py-6 text-center">
      <BookOpenCheck className="size-10 text-primary" strokeWidth={1.4} />
      <p className="mt-4 font-book text-2xl">
        OpenBook<span className="italic text-muted-foreground">Translation</span>
      </p>
      <p className="mt-1 text-[0.88rem] text-muted-foreground" data-testid="app-version">
        {health ? `Version ${health.version}` : offline ? 'The local server is not reachable' : 'Checking the version…'}
      </p>
      {health?.engine_override && (
        <p className="mt-2 rounded-full bg-warn/12 px-2.5 py-0.5 text-[0.78rem] text-warn">
          Every job runs on the “{health.engine_override}” engine (demo mode)
        </p>
      )}
      <section className="mt-6 w-full max-w-md" aria-label="Updates">
        <Updates />
      </section>
      <p className="mt-6 max-w-sm text-[0.88rem] leading-relaxed text-muted-foreground">
        Translates whole books with the AI services you already use. Runs on your computer, sends no telemetry, and is free software under the Apache 2.0
        license.
      </p>
      <a
        href="https://github.com/AlvaroVeloso070/openbooktranslation"
        target="_blank"
        rel="noreferrer"
        className="mt-4 text-[0.88rem] text-primary underline-offset-4 hover:underline"
      >
        Source code and documentation
      </a>
    </div>
  )
}
