/**
 * Setting up an engine from the app (E15, ADR 0012), shared by the Engines panel and the
 * first-run assistant:
 *
 * - {@link InstallFlow}: the consent step (the exact command, the vendor, its documentation and,
 *   for a `terminal` recipe, that a window opens), then the installer's live output with Cancel.
 *   A prerequisite (Node.js) is installed first, then the engine's own installer is offered.
 * - {@link SignInFlow}: "Open sign-in window" (the vendor's sign-in in a terminal window), then
 *   "Waiting for you to sign in…" while the engine is checked every 5 seconds, with Check again
 *   and Cancel. Without a terminal, the command to run is shown instead.
 * - {@link ModelDownload}: the recommended Ollama model and its download, with progress; in the
 *   Engines panel also any other model, by name.
 * - {@link EngineSetupActions}: what an Engines card offers for the engine's state: Install…,
 *   sign in, the model download, Check again, Show command (the textual fallback: the vendor's
 *   documented command and the setup hint) and "Use a different location…".
 *
 * Nothing here handles a credential: the vendor's own tool signs the user in.
 */
import { Check, ClipboardCopy, Download, ExternalLink, Loader2, LogIn, RotateCcw, Square } from 'lucide-react'
import { useEffect, useId, useRef, useState, type ReactNode } from 'react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import type { EngineHealthOut, EngineOut } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { shortEngineName, useEngines } from '@/stores/engines'
import { CliPathField } from '@/features/settings/CliPathField'
import { HEALTH_TEXT } from '@/features/settings/labels'
import { Alert, Cmd, WithCommands } from '@/features/settings/parts'
import type { SettingsPanel } from '@/features/settings/useSettingsPanel'
import { useInstall, useModelPull, useSignIn } from './hooks'
import { setupApi, SIGN_IN_ENGINES, type InstallPlan } from './setupApi'

// ---------------------------------------------------------------- small parts

/** A command to read (and copy): wrapped, monospaced, with a copy button. */
export function CodeBlock({ children, label }: { children: string; label: string }) {
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(children)
      toast('Copied')
    } catch {
      toast.error('Could not copy. Select the command and copy it yourself.')
    }
  }
  return (
    <div className="relative rounded-lg border border-border bg-foreground/[0.04]">
      <pre
        className="max-h-40 overflow-auto rounded-lg px-3 py-2 pr-10 font-mono text-[0.78rem] leading-relaxed break-all whitespace-pre-wrap outline-none focus-visible:ring-2 focus-visible:ring-ring"
        aria-label={label}
        tabIndex={0}
      >
        {children}
      </pre>
      <Button
        type="button"
        size="icon-xs"
        variant="ghost"
        className="absolute top-1.5 right-1.5"
        onClick={() => void copy()}
        aria-label={`Copy ${label.toLowerCase()}`}
      >
        <ClipboardCopy />
      </Button>
    </div>
  )
}

function SourceLink({ href, children }: { href: string; children: ReactNode }) {
  return (
    <a href={href} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-primary underline-offset-4 hover:underline">
      {children}
      <ExternalLink className="size-3" aria-hidden />
      <span className="sr-only">(opens in a new tab)</span>
    </a>
  )
}

function Waiting({ children }: { children: ReactNode }) {
  return (
    <p className="flex items-center gap-2 text-[0.88rem]" role="status">
      <Loader2 className="size-4 animate-spin text-muted-foreground" aria-hidden />
      {children}
    </p>
  )
}

function Done({ children }: { children: ReactNode }) {
  return (
    <p className="flex items-center gap-2 text-[0.88rem] text-ok" role="status">
      <Check className="size-4" aria-hidden />
      {children}
    </p>
  )
}

const hostOf = (url: string) => {
  try {
    return new URL(url).host
  } catch {
    return url
  }
}

// ---------------------------------------------------------------- install

/** The installer's output, newest at the bottom. */
function InstallLog({ lines, running }: { lines: string[]; running: boolean }) {
  const box = useRef<HTMLPreElement>(null)
  useEffect(() => {
    const el = box.current
    if (el) el.scrollTop = el.scrollHeight
  }, [lines.length])
  return (
    <pre
      ref={box}
      role="log"
      aria-label="Installer output"
      aria-live="polite"
      tabIndex={0}
      className="h-40 overflow-auto rounded-lg border border-border bg-black/80 px-3 py-2 font-mono text-[0.75rem] leading-relaxed whitespace-pre-wrap text-white/90 outline-none focus-visible:ring-2 focus-visible:ring-ring"
    >
      {lines.length === 0 ? (running ? 'Starting the installer…' : 'No output.') : lines.join('\n')}
    </pre>
  )
}

function Consent({ plan, prerequisite, engine }: { plan: InstallPlan; prerequisite: string | null; engine: EngineOut }) {
  const recipe = plan.recipe!
  const first = plan.next_recipe !== null && plan.next_recipe !== undefined
  return (
    <div className="space-y-3 text-[0.88rem] leading-relaxed">
      {prerequisite && (
        <Done>
          {prerequisite === 'node' ? 'Node.js' : prerequisite} is installed. Next, install {shortEngineName(engine.display_name)}.
        </Done>
      )}
      <p>
        {first ? (
          <>
            {shortEngineName(engine.display_name)} needs <Cmd>{recipe.tool}</Cmd> first. The app runs {recipe.vendor}’s official installer:
          </>
        ) : (
          <>
            The app runs {recipe.vendor}’s official installer for <Cmd>{recipe.tool}</Cmd>. This is the exact command:
          </>
        )}
      </p>
      <CodeBlock label="Install command">{recipe.command}</CodeBlock>
      <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-[0.82rem]">
        <dt className="text-muted-foreground">From</dt>
        <dd>{recipe.vendor}</dd>
        <dt className="text-muted-foreground">Documented at</dt>
        <dd className="min-w-0 truncate">
          <SourceLink href={recipe.source_url}>{hostOf(recipe.source_url)}</SourceLink>
        </dd>
      </dl>
      {recipe.mode === 'terminal' && (
        <Alert tone="info">This installer may ask for your password or for answers, so it opens in a terminal window where you can reply to it.</Alert>
      )}
      {recipe.note && <p className="text-[0.82rem] text-muted-foreground">{recipe.note}</p>}
      {plan.simulated && <p className="text-[0.82rem] text-muted-foreground">{plan.message}</p>}
    </div>
  )
}

/** Install an engine's tool: consent, then the live output (E15-3). */
export function InstallFlow({ engine }: { engine: EngineOut }) {
  const install = useInstall(engine.id)
  const checking = useEngines((s) => !!s.health[engine.id]?.checking)
  const { plan, phase } = install
  const recipe = plan?.recipe ?? null
  const checkAgain = () => void useEngines.getState().check(engine.id)

  if (install.planError)
    return (
      <Alert>
        <p>The install method could not be loaded. {install.planError}</p>
        <Button size="sm" variant="outline" className="mt-2" onClick={() => void install.loadPlan()}>
          Try again
        </Button>
      </Alert>
    )
  if (!plan)
    return (
      <div className="grid place-items-center py-6 text-muted-foreground" role="status">
        <Loader2 className="size-5 animate-spin" aria-label="Loading the install method" />
      </div>
    )
  if (plan.status === 'not_needed') return <p className="text-[0.88rem] text-muted-foreground">{plan.message}</p>
  if (plan.status === 'manual' || !recipe)
    return (
      <div className="space-y-2 text-[0.88rem] leading-relaxed">
        <p>{plan.message}</p>
        {plan.manual_url && <SourceLink href={plan.manual_url}>Open the install instructions</SourceLink>}
      </div>
    )

  if (phase === 'idle' || phase === 'starting')
    return (
      <div className="space-y-3">
        <Consent plan={plan} prerequisite={install.prerequisite} engine={engine} />
        {install.message && <Alert tone="warn">{install.message}</Alert>}
        <div className="flex justify-end">
          <Button size="sm" onClick={() => void install.start()} disabled={phase === 'starting'}>
            {phase === 'starting' ? <Loader2 className="animate-spin" /> : <Download />}
            {recipe.mode === 'terminal' ? 'Open the installer' : `Install ${recipe.tool}`}
          </Button>
        </div>
      </div>
    )

  if (phase === 'terminal_opened' || phase === 'not_opened')
    return (
      <div className="space-y-3 text-[0.88rem] leading-relaxed">
        {phase === 'terminal_opened' ? (
          <p>A terminal window opened with the installer. Follow it there (it may ask for your password), then choose Check again.</p>
        ) : (
          <>
            <p>No terminal window could be opened. Open a terminal, run this command, then choose Check again:</p>
            <CodeBlock label="Install command">{recipe.command}</CodeBlock>
          </>
        )}
        <div className="flex justify-end gap-2">
          <Button size="sm" variant="ghost" onClick={install.reset}>
            Back
          </Button>
          <Button size="sm" variant="outline" onClick={checkAgain} disabled={checking}>
            {checking && <Loader2 className="animate-spin" />} Check again
          </Button>
        </div>
      </div>
    )

  const running = phase === 'running' || phase === 'cancelling'
  const run = install.run?.recipe ?? recipe
  return (
    <div className="space-y-3">
      {running ? <Waiting>Installing {run.tool}…</Waiting> : phase === 'succeeded' ? <Done>{run.tool} is installed.</Done> : null}
      <InstallLog lines={install.lines} running={running} />
      {(phase === 'failed' || phase === 'timed_out' || phase === 'cancelled') && (
        <Alert tone={phase === 'cancelled' ? 'warn' : 'danger'}>
          <p>{install.message ?? 'The installer did not finish.'}</p>
          <p className="mt-1 text-muted-foreground">
            You can try again, or install it yourself: <SourceLink href={run.source_url}>{run.vendor}’s instructions</SourceLink>
          </p>
        </Alert>
      )}
      <div className="flex justify-end gap-2">
        {running && (
          <Button size="sm" variant="outline" onClick={() => void install.cancel()} disabled={phase === 'cancelling'}>
            {phase === 'cancelling' ? <Loader2 className="animate-spin" /> : <Square />} Cancel install
          </Button>
        )}
        {(phase === 'failed' || phase === 'timed_out' || phase === 'cancelled') && (
          <Button size="sm" variant="outline" onClick={install.reset}>
            <RotateCcw /> Try again
          </Button>
        )}
      </div>
    </div>
  )
}

/** The consent dialog of the Engines panel's "Install…" button. */
export function InstallDialog({ engine, open, onOpenChange }: { engine: EngineOut; open: boolean; onOpenChange: (open: boolean) => void }) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Install {shortEngineName(engine.display_name)}</DialogTitle>
          <DialogDescription>Nothing runs until you choose Install. You can close this window: the installer keeps going.</DialogDescription>
        </DialogHeader>
        {open && <InstallFlow engine={engine} />}
      </DialogContent>
    </Dialog>
  )
}

// ---------------------------------------------------------------- sign in

/** What the sign-in window is for, before it opens (the server's instructions follow after). */
const SIGN_IN_BEFORE: Record<string, string> = {
  'claude-subscription': 'A terminal window opens with Claude’s command-line tool. Type /login there and sign in with your Claude plan in the browser.',
  'codex-cli': 'A terminal window opens with the Codex CLI. Sign in with your ChatGPT account in the browser.',
  'gemini-cli': 'A terminal window opens with the Gemini CLI. Choose how to sign in (a Gemini API key or a Code Assist license) and follow its prompts.',
}

/** Sign in with the vendor's own tool, in a terminal window (E15-4). */
export function SignInFlow({ engine, onReady }: { engine: EngineOut; onReady?: () => void }) {
  const signIn = useSignIn(engine.id)
  const name = shortEngineName(engine.display_name)
  const { phase, login } = signIn
  const onReadyRef = useRef(onReady)
  useEffect(() => {
    onReadyRef.current = onReady
  })
  useEffect(() => {
    if (phase === 'ready') onReadyRef.current?.()
  }, [phase])

  if (phase === 'ready') return <Done>Signed in. {name} is ready.</Done>

  if (phase === 'waiting')
    return (
      <div className="space-y-3 text-[0.88rem] leading-relaxed" role="group" aria-label={`Sign in to ${name}`}>
        {login?.opened ? (
          <p>A terminal window opened. {login.instructions}</p>
        ) : (
          <>
            <p>No terminal window could be opened. Open a terminal and run this command, then sign in there. {login?.instructions}</p>
            {login && <CodeBlock label="Sign-in command">{login.command}</CodeBlock>}
          </>
        )}
        <Waiting>Waiting for you to sign in…</Waiting>
        <div className="flex flex-wrap justify-end gap-2">
          <Button size="sm" variant="ghost" onClick={signIn.cancel}>
            Cancel
          </Button>
          <Button size="sm" variant="outline" onClick={() => void signIn.checkNow()} disabled={signIn.checking}>
            {signIn.checking && <Loader2 className="animate-spin" />} Check again
          </Button>
        </div>
      </div>
    )

  return (
    <div className="space-y-3 text-[0.88rem] leading-relaxed" role="group" aria-label={`Sign in to ${name}`}>
      {phase === 'timed_out' ? (
        <Alert tone="warn">Still not signed in after 10 minutes. Open the sign-in window again, or choose Check again if you have just finished.</Alert>
      ) : (
        <p>
          {SIGN_IN_BEFORE[engine.id] ?? 'A terminal window opens with the engine’s own tool, where you sign in.'} OpenBookTranslation never sees your password
          or your sign-in.
        </p>
      )}
      {signIn.error && <Alert>{signIn.error}</Alert>}
      <div className="flex flex-wrap justify-end gap-2">
        {phase === 'timed_out' && (
          <Button size="sm" variant="outline" onClick={() => void signIn.checkNow()} disabled={signIn.checking}>
            {signIn.checking && <Loader2 className="animate-spin" />} Check again
          </Button>
        )}
        <Button size="sm" onClick={() => void signIn.open()} disabled={phase === 'opening'}>
          {phase === 'opening' ? <Loader2 className="animate-spin" /> : <LogIn />} Open sign-in window
        </Button>
      </div>
    </div>
  )
}

// ---------------------------------------------------------------- Ollama model

const percent = (done: number | null | undefined, total: number | null | undefined) =>
  total && done !== null && done !== undefined ? Math.min(100, Math.round((done / total) * 100)) : null

/** What Ollama accepts as a model name (the server checks the same, `server/model_pull.py`). */
export const MODEL_NAME = /^[A-Za-z0-9][A-Za-z0-9._\-/:]{0,199}$/

const OLLAMA_LIBRARY = 'https://ollama.com/library'

/** A running download: the bar, Ollama's status and the percentage, and Cancel. */
function PullProgressView({ pull, name }: { pull: ReturnType<typeof useModelPull>; name: string }) {
  const { phase, progress } = pull
  const value = percent(progress?.completed, progress?.total)
  return (
    <div className="space-y-2">
      <Waiting>Downloading {name}…</Waiting>
      <div
        role="progressbar"
        aria-label={`Downloading ${name}`}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={value ?? undefined}
        className="h-1.5 overflow-hidden rounded-full bg-foreground/[0.08]"
      >
        <div className="h-full rounded-full bg-primary transition-[width] duration-300" style={{ width: `${value ?? 0}%` }} />
      </div>
      <p className="text-[0.8rem] text-muted-foreground tabular">
        {progress?.status ?? 'Starting'}
        {value !== null && ` · ${value}%`}
      </p>
      <div className="flex justify-end">
        <Button size="sm" variant="outline" onClick={() => void pull.cancel()} disabled={phase === 'cancelling'}>
          {phase === 'cancelling' ? <Loader2 className="animate-spin" /> : <Square />} Cancel download
        </Button>
      </div>
    </div>
  )
}

/** Any model by name: "Download a model" with a field, and a link to the Ollama library to pick one. */
function PullForm({ onStart }: { onStart: (name: string) => void }) {
  const id = useId()
  const [typed, setTyped] = useState('')
  const name = typed.trim()
  const valid = MODEL_NAME.test(name)
  return (
    <form
      className="space-y-1.5"
      noValidate
      onSubmit={(e) => {
        e.preventDefault()
        if (valid) onStart(name)
      }}
    >
      <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
        <label htmlFor={id} className="text-[0.88rem]">
          Download a model
        </label>
        {/* Always shown: where to find the names (and sizes) of the models Ollama offers. */}
        <span className="text-[0.8rem]">
          <SourceLink href={OLLAMA_LIBRARY}>See the available models on ollama.com</SourceLink>
        </span>
      </div>
      <div className="flex gap-2">
        <Input
          id={id}
          value={typed}
          onChange={(e) => setTyped(e.target.value)}
          placeholder="qwen3:8b"
          spellCheck={false}
          autoComplete="off"
          aria-invalid={(name !== '' && !valid) || undefined}
          className="h-8 flex-1 font-mono text-[0.82rem]"
        />
        <Button type="submit" size="sm" variant="outline" disabled={!valid}>
          <Download /> Download
        </Button>
      </div>
      <p className="text-[0.8rem] text-muted-foreground">
        {name !== '' && !valid ? (
          'Not a model name: use letters, digits and . _ - / : only.'
        ) : (
          <>
            Type the name of a model from the library, with its tag (for example <Cmd>qwen3:8b</Cmd>). Larger models translate better but need more memory.
          </>
        )}
      </p>
    </form>
  )
}

/**
 * Download an Ollama model (E15-5). Without `custom` (the first-run assistant), only the
 * recommended model is offered and `onModel` gets its name once Ollama has it. With `custom`
 * (Settings → Engines), any model can be downloaded by name as well, one after another.
 */
export function ModelDownload({ onModel, custom = false }: { onModel?: (name: string) => void; custom?: boolean }) {
  const pull = useModelPull()
  const { recommended, phase } = pull
  const checking = useEngines((s) => !!s.health.ollama?.checking)
  const installed = recommended?.installed === true
  const onModelRef = useRef(onModel)
  useEffect(() => {
    onModelRef.current = onModel
  })
  const ready = installed ? (recommended?.name ?? null) : phase === 'succeeded' ? pull.name : null
  useEffect(() => {
    if (ready) onModelRef.current?.(ready)
  }, [ready])

  if (phase === 'running' || phase === 'starting' || phase === 'cancelling') {
    return <PullProgressView pull={pull} name={pull.name ?? recommended?.name ?? 'the model'} />
  }

  if (pull.recommendedError)
    return (
      <div className="space-y-3">
        <Alert>
          <p>The recommended model could not be loaded. {pull.recommendedError}</p>
          <Button size="sm" variant="outline" className="mt-2" onClick={() => void pull.loadRecommended()}>
            Try again
          </Button>
        </Alert>
        {custom && <PullForm onStart={(name) => void pull.start(name)} />}
      </div>
    )
  if (!recommended)
    return (
      <div className="grid place-items-center py-4 text-muted-foreground" role="status">
        <Loader2 className="size-4 animate-spin" aria-label="Loading the recommended model" />
      </div>
    )

  if (recommended.installed === null)
    return (
      <div className="space-y-2 text-[0.88rem]">
        <Alert tone="warn">Ollama is not running, so it cannot download a model. Start Ollama, then check again.</Alert>
        <div className="flex justify-end">
          <Button
            size="sm"
            variant="outline"
            disabled={checking}
            onClick={() => {
              void pull.loadRecommended()
              void useEngines.getState().check('ollama')
            }}
          >
            {checking && <Loader2 className="animate-spin" />} Check again
          </Button>
        </div>
      </div>
    )

  const name = pull.name ?? recommended.name
  const stopped = (phase === 'failed' || phase === 'cancelled') && (
    <Alert tone={phase === 'failed' ? 'danger' : 'warn'}>{pull.message ?? 'The download stopped.'}</Alert>
  )

  if (!custom) {
    if (installed || phase === 'succeeded') return <Done>{name} is downloaded. Ollama is ready to translate with it.</Done>
    return (
      <div className="space-y-3 text-[0.88rem] leading-relaxed">
        <p>
          Ollama needs a model to translate with. We suggest <Cmd>{recommended.name}</Cmd> (about {recommended.size}): {recommended.description}
        </p>
        {stopped}
        <div className="flex justify-end">
          <Button size="sm" onClick={() => void pull.start(recommended.name)}>
            <Download /> Download {recommended.name}
          </Button>
        </div>
      </div>
    )
  }

  // Settings → Engines: the last download's outcome, the recommended model, then any model.
  const offerRecommended = !installed && !(phase === 'succeeded' && pull.name === recommended.name)
  return (
    <div className="space-y-3 text-[0.88rem] leading-relaxed">
      {phase === 'succeeded' && <Done>{name} is downloaded. Choose it as the model below to translate with it.</Done>}
      {stopped}
      {offerRecommended ? (
        <div className="space-y-2">
          <p>
            We suggest <Cmd>{recommended.name}</Cmd> (about {recommended.size}): {recommended.description}
          </p>
          <div className="flex justify-end">
            <Button size="sm" onClick={() => void pull.start(recommended.name)}>
              <Download /> Download {recommended.name}
            </Button>
          </div>
        </div>
      ) : (
        installed && (
          <p className="text-[0.8rem] text-muted-foreground">
            The recommended model, <Cmd>{recommended.name}</Cmd>, is installed.
          </p>
        )
      )}
      <PullForm onStart={(model) => void pull.start(model)} />
    </div>
  )
}

// ---------------------------------------------------------------- Show command

/** The textual fallback: the vendor's documented install command, and the setup hint. */
function CommandFallback({ engine, health }: { engine: EngineOut; health: EngineHealthOut | null }) {
  const [plan, setPlan] = useState<InstallPlan | null>(null)
  const notInstalled = health?.status === 'not_installed'
  useEffect(() => {
    if (!notInstalled) return
    let live = true
    setupApi.installPlan(engine.id, { toast: false }).then(
      (p) => live && setPlan(p),
      () => {},
    )
    return () => {
      live = false
    }
  }, [engine.id, notInstalled])
  const recipe = notInstalled ? (plan?.next_recipe ?? plan?.recipe) : null
  return (
    <div className="space-y-2 rounded-lg border border-border px-3 py-2.5 text-[0.85rem] leading-relaxed" data-testid="setup-fallback">
      {recipe && plan && !plan.simulated && (
        <>
          <p>To install it yourself, run this in a terminal:</p>
          <CodeBlock label="Install command">{recipe.documented_command}</CodeBlock>
          <p className="text-muted-foreground">
            As documented by {recipe.vendor}: <SourceLink href={recipe.source_url}>{hostOf(recipe.source_url)}</SourceLink>
          </p>
        </>
      )}
      {notInstalled && plan?.status === 'manual' && plan.manual_url && <SourceLink href={plan.manual_url}>Install instructions</SourceLink>}
      <p className="text-muted-foreground">
        <WithCommands text={health?.hint ?? engine.setup_hint} />
      </p>
    </div>
  )
}

// ---------------------------------------------------------------- the card's actions

/** The setup actions of one engine card in Settings → Engines. */
export function EngineSetupActions({ engine, panel }: { engine: EngineOut; panel: SettingsPanel }) {
  const entry = useEngines((s) => s.health[engine.id])
  const result = entry?.result ?? null
  const checking = !!entry?.checking
  const status = result?.status ?? null
  const [installing, setInstalling] = useState(false)
  const [fallback, setFallback] = useState(false)
  // Once shown, the sign-in stays (it says "Signed in" when the engine turns ready).
  const [signingIn, setSigningIn] = useState(false)
  if (status === 'auth_required' && !signingIn && SIGN_IN_ENGINES.has(engine.id)) setSigningIn(true)
  const apiKey = engine.id === 'anthropic-api'

  const check = async () => {
    const answer = await useEngines.getState().check(engine.id)
    if (answer?.status === 'ok') toast(`${engine.display_name} is ready`)
  }

  return (
    <div className="space-y-3">
      {/* The API key field shows its own "Test connection" result. */}
      {result && status !== 'ok' && !apiKey && (
        <Alert tone="warn">
          <p>{result.message ?? HEALTH_TEXT[result.status].label}</p>
        </Alert>
      )}
      {signingIn && (status === 'auth_required' || status === 'ok') && <SignInFlow engine={engine} onReady={() => toast(`${engine.display_name} is ready`)} />}
      {/* Ollama runs (with or without a model): download the recommended model or any other. */}
      {engine.id === 'ollama' && (status === 'error' || status === 'ok') && <ModelDownload custom />}
      <div className={cn('flex flex-wrap items-center gap-2', status === null && !apiKey && 'justify-between')}>
        {status === null && !apiKey && <p className="text-[0.85rem] text-muted-foreground">Not checked yet.</p>}
        <div className="flex flex-wrap items-center gap-2">
          {status === 'not_installed' && (
            <Button size="sm" onClick={() => setInstalling(true)}>
              <Download /> Install…
            </Button>
          )}
          {!apiKey && (
            <Button size="sm" variant="outline" onClick={() => void check()} disabled={checking}>
              {checking && <Loader2 className="animate-spin" />} {status === null ? 'Check now' : 'Check again'}
            </Button>
          )}
          {status !== 'ok' && engine.id !== 'fake' && (
            <Button size="sm" variant="ghost" aria-expanded={fallback} onClick={() => setFallback((v) => !v)}>
              {fallback ? 'Hide command' : 'Show command'}
            </Button>
          )}
        </div>
      </div>
      {fallback && status !== 'ok' && <CommandFallback engine={engine} health={result} />}
      {engine.cli_name && <CliPathField engine={engine} panel={panel} />}
      <InstallDialog engine={engine} open={installing} onOpenChange={setInstalling} />
    </div>
  )
}
