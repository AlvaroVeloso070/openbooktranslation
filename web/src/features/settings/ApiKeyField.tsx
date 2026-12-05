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
import { ApiError } from '@/lib/api/client'
import { useEngineStatus } from '@/stores/engineStatus'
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
  const where = status.backend ?? 'the system keychain'
  if (status.source === 'environment')
    return (
      <p>
        Using <Cmd>ANTHROPIC_API_KEY</Cmd> from the environment the app was started in. It wins over a saved key
        {status.stored ? `, so the key saved in ${where} is not used while it is set.` : '.'}
      </p>
    )
  if (status.source === 'keychain') return <p>Using the key saved in {where}.</p>
  if (status.source === 'sdk')
    return (
      <p>
        No key is saved. The Anthropic SDK looks for its own sign-in, for example from <Cmd>ant auth login</Cmd>.
      </p>
    )
  return <p>No key was found.</p>
}

export function ApiKeyField() {
  const [status, setStatus] = useState<CredentialStatus | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [value, setValue] = useState('')
  const [reveal, setReveal] = useState(false)
  const [busy, setBusy] = useState<null | 'save' | 'test' | 'remove'>(null)
  const [problem, setProblem] = useState<Problem | null>(null)
  const [replacing, setReplacing] = useState(false)
  const health = useEngineStatus((s) => s.health[ENGINE])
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
      setProblem({ message: 'This does not look like an API key: it should be 20 to 400 characters, without spaces. Anthropic keys start with “sk-ant-”.' })
      return
    }
    setProblem(null)
    setBusy('save')
    try {
      await settingsApi.saveKey(ENGINE, key, { toast: false })
      useEngineStatus.getState().forget(ENGINE)
      setReplacing(false)
      toast('API key saved', { description: `It is kept in ${status?.backend ?? 'the system keychain'}, not in the app’s files.` })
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
    await useEngineStatus.getState().check(ENGINE)
    setTested(true)
    setBusy(null)
  }

  const remove = async () => {
    setBusy('remove')
    setProblem(null)
    setTested(false)
    try {
      await settingsApi.deleteKey(ENGINE, { toast: false })
      useEngineStatus.getState().forget(ENGINE)
      toast('API key removed from the keychain')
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
      setProblem({ message: 'The browser did not allow reading the clipboard. Click the field and paste with Ctrl+V (⌘V on a Mac).' })
    }
  }

  if (!status)
    return loadError ? (
      <Alert>
        <p>The key’s status could not be read. {loadError}</p>
        <Button size="sm" variant="outline" className="mt-2" onClick={() => void refresh()}>
          Try again
        </Button>
      </Alert>
    ) : (
      <div className="flex items-center gap-2 text-[0.85rem] text-muted-foreground" role="status">
        <Loader2 className="size-3.5 animate-spin" /> Reading the key’s status…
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
            <p className="font-mono text-[0.85rem] tracking-wide" aria-label={`Saved key ending in ${status.last4 ?? 'unknown'}`}>
              ••••••••••••{status.last4}
            </p>
            <p className="text-xs text-muted-foreground">Saved in {status.backend ?? 'the system keychain'}</p>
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
                aria-label="Anthropic API key"
                aria-invalid={!!problem}
                className="pr-16 font-mono text-[0.85rem]"
              />
              <div className="absolute right-1 top-1/2 flex -translate-y-1/2 gap-0.5">
                <button
                  type="button"
                  onClick={() => void paste()}
                  disabled={!canSave || !!busy}
                  className="grid size-6 place-items-center rounded text-muted-foreground outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-40"
                  aria-label="Paste key"
                  title="Paste"
                >
                  <ClipboardPaste className="size-3.5" />
                </button>
                <button
                  type="button"
                  onClick={() => setReveal((r) => !r)}
                  disabled={!canSave}
                  className="grid size-6 place-items-center rounded text-muted-foreground outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-40"
                  aria-label={reveal ? 'Hide key' : 'Show key'}
                  aria-pressed={reveal}
                >
                  {reveal ? <EyeOff className="size-3.5" /> : <Eye className="size-3.5" />}
                </button>
              </div>
            </div>
            <Button onClick={() => void save()} disabled={!canSave || !value.trim() || !!busy}>
              {busy === 'save' && <Loader2 className="animate-spin" />} Save to keychain
            </Button>
            {replacing && (
              <Button variant="ghost" onClick={() => (setReplacing(false), setValue(''), setProblem(null))} disabled={!!busy}>
                Cancel
              </Button>
            )}
          </div>
          {!canSave && (
            <Alert tone="info">
              <p>
                There is no secure keychain on this system{' '}
                <span className="text-muted-foreground">(on Linux, start a Secret Service such as GNOME Keyring or KWallet)</span>, so the key cannot be saved
                here. Instead, set <Cmd>ANTHROPIC_API_KEY</Cmd> in the environment that starts OpenBookTranslation, or sign in with <Cmd>ant auth login</Cmd>.
              </p>
            </Alert>
          )}
        </div>
      )}

      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" variant="outline" onClick={() => void test()} disabled={!!busy}>
          {busy === 'test' && <Loader2 className="animate-spin" />} Test connection
        </Button>
        {showStored && canSave && (
          <Button size="sm" variant="ghost" onClick={() => (setReplacing(true), setTested(false))} disabled={!!busy}>
            Replace key
          </Button>
        )}
        {status.stored && (
          <Button size="sm" variant="ghost" className="ml-auto text-destructive hover:text-destructive" onClick={() => void remove()} disabled={!!busy}>
            {busy === 'remove' && <Loader2 className="animate-spin" />} Remove
          </Button>
        )}
      </div>

      {result &&
        (result.status === 'ok' ? (
          <p className="flex items-center gap-1.5 text-[0.85rem] text-ok" role="status">
            <Check className="size-3.5" /> Connected. The Anthropic API engine is ready.
          </p>
        ) : (
          <Alert tone="warn">
            <p>{result.message ?? 'The engine is not ready.'}</p>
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
          The key is kept in {status.backend ?? 'the system keychain'}, not in the app’s files, and is sent only to Anthropic. If <Cmd>ANTHROPIC_API_KEY</Cmd>{' '}
          is set when the app starts, that one is used instead.
        </p>
      )}
    </div>
  )
}
