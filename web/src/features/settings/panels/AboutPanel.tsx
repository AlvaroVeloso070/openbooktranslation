import { BookOpenCheck, Coffee, Loader2, RefreshCw } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Button } from '@/components/ui/button'
import { Switch } from '@/components/ui/switch'
import { isTranslating } from '@/features/system/quit'
import { systemApi, type UpdateOut } from '@/features/system/systemApi'
import { useT } from '@/i18n'
import type { ApiError } from '@/lib/api/client'
import { formatRelative } from '@/lib/format'
import { useAppSettings } from '@/stores/appSettings'
import { useLibrary } from '@/stores/library'
import { useServer } from '@/stores/server'
import { useUi } from '@/stores/ui'
import { Alert, Cmd, Group, Row } from '../parts'

/**
 * The update part of About (E14-4, ADR 0011): nothing is checked until the user says so. The
 * first-run assistant asks the question (E15-6); About asks it only while it has no answer (an
 * install from before the assistant, or a skipped question), and otherwise shows the switch.
 */
function Updates() {
  const t = useT()
  const a = t.settings.about
  const privacy = t.settings.updatePrivacy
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
      <Alert>
        {a.loadFailed} {loadError}
      </Alert>
    ) : (
      <div className="grid place-items-center py-6 text-muted-foreground" role="status">
        <Loader2 className="size-4 animate-spin" aria-label={a.loading} />
      </div>
    )

  const lastCheck = status.last_check ? a.lastChecked(formatRelative(status.last_check)) : a.notChecked

  return (
    <div className="space-y-3 text-left">
      {status.auto === null ? (
        <div className="rounded-xl border border-border bg-card/50 px-4 py-3" role="group" aria-label={a.autoGroup}>
          <p className="text-[0.92rem]">{a.askAuto}</p>
          <p className="mt-0.5 text-[0.8rem] leading-relaxed text-muted-foreground">
            {privacy} {a.untilChoose}
          </p>
          <div className="mt-3 flex gap-2">
            <Button size="sm" onClick={() => void setAuto(true)} disabled={saving}>
              {a.yesDaily}
            </Button>
            <Button size="sm" variant="outline" onClick={() => void setAuto(false)} disabled={saving}>
              {a.noAsk}
            </Button>
          </div>
        </div>
      ) : (
        <Group>
          <Row label={a.autoLabel} htmlFor="updates-auto" hint={privacy}>
            <Switch id="updates-auto" checked={status.auto} disabled={saving} onCheckedChange={(v) => void setAuto(v)} />
          </Row>
        </Group>
      )}

      <div className="flex items-center justify-between gap-4">
        <p className="text-[0.85rem] text-muted-foreground" role="status">
          {status.latest ? a.available(status.latest) : status.checked && !status.error ? a.latest : lastCheck}
        </p>
        <Button size="sm" variant="outline" onClick={() => void checkNow()} disabled={checking}>
          {checking ? <Loader2 className="animate-spin" /> : <RefreshCw />} {a.checkNow}
        </Button>
      </div>

      {status.error && (
        <Alert tone="warn">
          {a.checkFailed} {status.error}
        </Alert>
      )}
      {loadError && <Alert>{loadError}</Alert>}

      {status.latest &&
        (status.can_apply ? (
          <div className="flex items-center justify-between gap-4 rounded-xl border border-primary/30 bg-primary/5 px-4 py-3">
            <p className="text-[0.85rem] leading-relaxed">{translating ? a.pauseToUpdate : a.restartNote}</p>
            <Button size="sm" onClick={() => void apply()} disabled={applying || translating}>
              {applying && <Loader2 className="animate-spin" />} {a.updateRestart}
            </Button>
          </div>
        ) : (
          <Alert tone="info">
            {a.notInstaller} <Cmd>{status.command}</Cmd>
          </Alert>
        ))}
    </div>
  )
}

const WEBSITE = 'https://openbooktranslation.app'
const SOURCE = 'https://github.com/AlvaroVeloso070/openbooktranslation'
const SUPPORT = 'https://buymeacoffee.com/veloso.dev'

export function AboutPanel() {
  const a = useT().settings.about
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
        {health ? a.version(health.version) : offline ? a.unreachable : a.checkingVersion}
      </p>
      {health?.engine_override && <p className="mt-2 rounded-full bg-warn/12 px-2.5 py-0.5 text-[0.78rem] text-warn">{a.demo(health.engine_override)}</p>}
      <section className="mt-6 w-full max-w-md" aria-label={a.updates}>
        <Updates />
      </section>
      <p className="mt-6 max-w-sm text-[0.88rem] leading-relaxed text-muted-foreground">{a.blurb}</p>
      <div className="mt-4 flex flex-wrap justify-center gap-x-5 gap-y-1 text-[0.88rem]">
        <a href={WEBSITE} target="_blank" rel="noreferrer" className="text-primary underline-offset-4 hover:underline">
          {a.website}
        </a>
        <a href={SOURCE} target="_blank" rel="noreferrer" className="text-primary underline-offset-4 hover:underline">
          {a.sourceCode}
        </a>
      </div>
      <p className="mt-6 max-w-sm text-[0.85rem] leading-relaxed text-muted-foreground">{a.supportNote}</p>
      {/* A plain link styled as Buy Me a Coffee's button: the app loads nothing from third parties. */}
      <a
        href={SUPPORT}
        target="_blank"
        rel="noreferrer"
        className="mt-3 inline-flex h-10 items-center gap-2 rounded-lg border border-black bg-[#FFDD00] px-4 text-[0.95rem] font-semibold text-black shadow-sm transition-transform hover:-translate-y-0.5 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary"
      >
        <Coffee className="size-4" strokeWidth={2} aria-hidden="true" />
        {a.support}
      </a>
    </div>
  )
}
