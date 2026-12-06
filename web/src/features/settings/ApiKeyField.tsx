/**
 * The Anthropic API key (ADR 0010): saved in the OS keychain through the local server, never in
 * the browser.
 *
 * - The key typed or pasted here lives only in this component's input state. It is dropped the
 *   moment "Save to keychain" is pressed, before the request finishes and whatever its outcome,
 *   and it is never put in a store, `localStorage`, the URL or a log.
 * - The server answers with the status only: where the engine's credentials come from, whether a
 *   key is saved, its last four characters and the keychain's name. The key is never shown again.
 * - Without a secure keychain, saving is disabled and the alternatives are explained
 *   (`ANTHROPIC_API_KEY`, `ant auth login`).
 */
import { Check, ClipboardPaste, Eye, EyeOff, KeyRound, Loader2 } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { getT, useT } from '@/i18n'
import { ApiError } from '@/lib/api/client'
import { useEngines } from '@/stores/engines'
import { Alert, Cmd } from './parts'
import { settingsApi, type CredentialStatus } from './settingsApi'

const ENGINE = 'anthropic-api'
/** What the server accepts (E12-3): 20–400 printable ASCII characters, no spaces. */
const KEY_SHAPE = /^[\x21-\x7e]{20,400}$/

type Problem = { message: string; hint?: string | null }

function problemOf(error: unknown): Problem {
  if (!(error instanceof ApiError)) return { message: String(error) }
  // A 422 names the field; its message never repeats the key.
  if (error.status === 422) return { message: error.fields[0]?.message ?? error.message }
  return { message: error.message, hint: error.hint }
}

function SourceLine({ status }: { status: CredentialStatus }) {
  const k = useT().settings.apiKey
  const backend = status.backend ?? null
  if (status.source === 'environment')
    return (
      <p>
        {k.env.before} <Cmd>ANTHROPIC_API_KEY</Cmd> {k.env.after}
        {status.stored ? k.envStoredIgnored(backend) : '.'}
      </p>
    )
  if (status.source === 'keychain') return <p>{k.usingSaved(backend)}</p>
  if (status.source === 'sdk')
    return (
      <p>
        {k.sdk.before} <Cmd>ant auth login</Cmd>
        {k.sdk.after}
      </p>
    )
  return <p>{k.none}</p>
}

export function ApiKeyField() {
  const t = useT()
  const k = t.settings.apiKey
  const [status, setStatus] = useState<CredentialStatus | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [value, setValue] = useState('')
  const [reveal, setReveal] = useState(false)
  const [busy, setBusy] = useState<null | 'save' | 'test' | 'remove'>(null)
  const [problem, setProblem] = useState<Problem | null>(null)
  const [replacing, setReplacing] = useState(false)
  const health = useEngines((s) => s.health[ENGINE]?.result ?? null)
  const [tested, setTested] = useState(false)

  const refresh = useCallback(async () => {
    try {
      setStatus(await settingsApi.credential(ENGINE, { toast: false }))
      setLoadError(null)
    } catch (error) {
      setLoadError(error instanceof Error ? error.message : String(error))
    }
  }, [])

  useEffect(() => {
    let live = true
    settingsApi.credential(ENGINE, { toast: false }).then(
      (s) => live && setStatus(s),
      (error: unknown) => live && setLoadError(error instanceof Error ? error.message : String(error)),
    )
    return () => {
      live = false
    }
  }, [])

  const save = async () => {
    const key = value.trim()
    // The key leaves the component's state now, whatever happens next: it is sent once and never kept.
    setValue('')
    setReveal(false)
    setTested(false)
    if (!KEY_SHAPE.test(key)) {
      setProblem({ message: getT().settings.apiKey.badShape })
      return
    }
    setProblem(null)
    setBusy('save')
    try {
      await settingsApi.saveKey(ENGINE, key, { toast: false })
      useEngines.getState().forget(ENGINE)
      setReplacing(false)
      toast(getT().settings.apiKey.saved, { description: getT().settings.apiKey.savedWhere(status?.backend ?? null) })
    } catch (error) {
      setProblem(problemOf(error))
    } finally {
      setBusy(null)
      await refresh()
    }
  }

  const test = async () => {
    setBusy('test')
    setTested(false)
    await useEngines.getState().check(ENGINE)
    setTested(true)
    setBusy(null)
  }

  const remove = async () => {
    setBusy('remove')
    setProblem(null)
    setTested(false)
    try {
      await settingsApi.deleteKey(ENGINE, { toast: false })
      useEngines.getState().forget(ENGINE)
      toast(getT().settings.apiKey.removed)
    } catch (error) {
      setProblem(problemOf(error))
    } finally {
      setBusy(null)
      await refresh()
    }
  }

  const paste = async () => {
    try {
      const text = await navigator.clipboard.readText()
      setValue(text.trim())
      setProblem(null)
    } catch {
      setProblem({ message: getT().settings.apiKey.pasteFailed })
    }
  }

  if (!status)
    return loadError ? (
      <Alert>
        <p>
          {k.statusFailed} {loadError}
        </p>
        <Button size="sm" variant="outline" className="mt-2" onClick={() => void refresh()}>
          {t.common.retry}
        </Button>
      </Alert>
    ) : (
      <div className="flex items-center gap-2 text-[0.85rem] text-muted-foreground" role="status">
        <Loader2 className="size-3.5 animate-spin" /> {k.reading}
      </div>
    )

  const canSave = status.keychain_available
  const showStored = status.stored && !replacing
  const result = tested && health ? health : null

  return (
    <div className="space-y-3" data-testid="api-key">
      <div className="text-[0.85rem] leading-relaxed text-muted-foreground" data-testid="api-key-source">
        <SourceLine status={status} />
      </div>

      {showStored ? (
        <div className="flex items-center gap-3 rounded-lg border border-border bg-foreground/[0.025] px-3 py-2.5">
          <KeyRound className="size-4 text-muted-foreground" />
          <div className="min-w-0 flex-1">
            <p className="font-mono text-[0.85rem] tracking-wide" aria-label={k.savedEnding(status.last4 ?? null)}>
              ••••••••••••{status.last4}
            </p>
            <p className="text-xs text-muted-foreground">{k.savedIn(status.backend ?? null)}</p>
          </div>
        </div>
      ) : (
        <div className="space-y-2">
          <div className="flex gap-2">
            <div className="relative flex-1">
              <Input
                type={reveal ? 'text' : 'password'}
                value={value}
                onChange={(e) => {
                  setValue(e.target.value)
                  setProblem(null)
                }}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && value.trim() && canSave && !busy) void save()
                }}
                placeholder="sk-ant-api03-…"
                autoComplete="off"
                spellCheck={false}
                autoCapitalize="off"
                disabled={!canSave || !!busy}
                aria-label={k.label}
                aria-invalid={!!problem}
                className="pr-16 font-mono text-[0.85rem]"
              />
              <div className="absolute right-1 top-1/2 flex -translate-y-1/2 gap-0.5">
                <button
                  type="button"
                  onClick={() => void paste()}
                  disabled={!canSave || !!busy}
                  className="grid size-6 place-items-center rounded text-muted-foreground outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-40"
                  aria-label={k.pasteKey}
                  title={k.paste}
                >
                  <ClipboardPaste className="size-3.5" />
                </button>
                <button
                  type="button"
                  onClick={() => setReveal((r) => !r)}
                  disabled={!canSave}
                  className="grid size-6 place-items-center rounded text-muted-foreground outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-40"
                  aria-label={reveal ? k.hide : k.show}
                  aria-pressed={reveal}
                >
                  {reveal ? <EyeOff className="size-3.5" /> : <Eye className="size-3.5" />}
                </button>
              </div>
            </div>
            <Button onClick={() => void save()} disabled={!canSave || !value.trim() || !!busy}>
              {busy === 'save' && <Loader2 className="animate-spin" />} {k.save}
            </Button>
            {replacing && (
              <Button variant="ghost" onClick={() => (setReplacing(false), setValue(''), setProblem(null))} disabled={!!busy}>
                {t.common.cancel}
              </Button>
            )}
          </div>
          {!canSave && (
            <Alert tone="info">
              <p>
                {k.noKeychain.before} <span className="text-muted-foreground">{k.noKeychain.linux}</span>
                {k.noKeychain.middle} <Cmd>ANTHROPIC_API_KEY</Cmd> {k.noKeychain.or} <Cmd>ant auth login</Cmd>
                {k.noKeychain.end}
              </p>
            </Alert>
          )}
        </div>
      )}

      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" variant="outline" onClick={() => void test()} disabled={!!busy}>
          {busy === 'test' && <Loader2 className="animate-spin" />} {k.test}
        </Button>
        {showStored && canSave && (
          <Button size="sm" variant="ghost" onClick={() => (setReplacing(true), setTested(false))} disabled={!!busy}>
            {k.replace}
          </Button>
        )}
        {status.stored && (
          <Button size="sm" variant="ghost" className="ml-auto text-destructive hover:text-destructive" onClick={() => void remove()} disabled={!!busy}>
            {busy === 'remove' && <Loader2 className="animate-spin" />} {k.remove}
          </Button>
        )}
      </div>

      {result &&
        (result.status === 'ok' ? (
          <p className="flex items-center gap-1.5 text-[0.85rem] text-ok" role="status">
            <Check className="size-3.5" /> {k.connected}
          </p>
        ) : (
          <Alert tone="warn">
            <p>{result.message ?? k.notReady}</p>
            {result.hint && <p className="mt-1 text-muted-foreground">{result.hint}</p>}
          </Alert>
        ))}

      {problem && (
        <Alert>
          <p>{problem.message}</p>
          {problem.hint && <p className="mt-1 text-muted-foreground">{problem.hint}</p>}
        </Alert>
      )}

      {canSave && (
        <p className="text-xs leading-relaxed text-muted-foreground">
          {k.keptIn.before(status.backend ?? null)} <Cmd>ANTHROPIC_API_KEY</Cmd> {k.keptIn.after}
        </p>
      )}
    </div>
  )
}
