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
 * - {@link StartFlow}: "Start Ollama" when it is installed but not running, then "Starting
 *   Ollama…" until it answers (or the command to run, when the app cannot start it).
 * - {@link ModelDownload}: the recommended Ollama model and its download, with progress; in the
 *   Engines panel also any other model, by name.
 * - {@link EngineSetupActions}: what an Engines card offers for the engine's state: Install…,
 *   sign in, Start Ollama, the model download, Check again, Show command (the textual fallback: the vendor's
 *   documented command and the setup hint) and "Use a different location…".
 *
 * Nothing here handles a credential: the vendor's own tool signs the user in.
 */
import { Check, ClipboardCopy, Download, ExternalLink, Loader2, LogIn, Play, RotateCcw, Square } from 'lucide-react'
import { useEffect, useId, useRef, useState, type ReactNode } from 'react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { getT, useT } from '@/i18n'
import type { EngineHealthOut, EngineOut } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { shortEngineName, useEngines } from '@/stores/engines'
import { CliPathField } from '@/features/settings/CliPathField'
import { HEALTH_TEXT } from '@/features/settings/labels'
import { Alert, Cmd, WithCommands } from '@/features/settings/parts'
import type { SettingsPanel } from '@/features/settings/useSettingsPanel'
import { useInstall, useModelPull, useSignIn, useStart } from './hooks'
import { setupApi, SIGN_IN_ENGINES, type InstallPlan } from './setupApi'

// ---------------------------------------------------------------- small parts

/** A command to read (and copy): wrapped, monospaced, with a copy button. */
export function CodeBlock({ children, label }: { children: string; label: string }) {
  const s = useT().settings.setup
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(children)
      toast(getT().settings.setup.copied)
    } catch {
      toast.error(getT().settings.setup.copyFailed)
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
      <Button type="button" size="icon-xs" variant="ghost" className="absolute top-1.5 right-1.5" onClick={() => void copy()} aria-label={s.copyLabel(label)}>
        <ClipboardCopy />
      </Button>
    </div>
  )
}

function SourceLink({ href, children }: { href: string; children: ReactNode }) {
  const t = useT()
  return (
    <a href={href} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-primary underline-offset-4 hover:underline">
      {children}
      <ExternalLink className="size-3" aria-hidden />
      <span className="sr-only">{t.settings.setup.opensNewTab}</span>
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
  const s = useT().settings.setup
  const box = useRef<HTMLPreElement>(null)
  useEffect(() => {
    const el = box.current
    if (el) el.scrollTop = el.scrollHeight
  }, [lines.length])
  return (
    <pre
      ref={box}
      role="log"
      aria-label={s.installerOutput}
      aria-live="polite"
      tabIndex={0}
      className="h-40 overflow-auto rounded-lg border border-border bg-black/80 px-3 py-2 font-mono text-[0.75rem] leading-relaxed whitespace-pre-wrap text-white/90 outline-none focus-visible:ring-2 focus-visible:ring-ring"
    >
      {lines.length === 0 ? (running ? s.startingInstaller : s.noOutput) : lines.join('\n')}
    </pre>
  )
}

function Consent({ plan, prerequisite, engine }: { plan: InstallPlan; prerequisite: string | null; engine: EngineOut }) {
  const s = useT().settings.setup
  const recipe = plan.recipe!
  const first = plan.next_recipe !== null && plan.next_recipe !== undefined
  return (
    <div className="space-y-3 text-[0.88rem] leading-relaxed">
      {prerequisite && <Done>{s.prereqInstalled(prerequisite === 'node' ? 'Node.js' : prerequisite, shortEngineName(engine.display_name))}</Done>}
      <p>
        {first ? (
          <>
            {s.needsFirst.before(shortEngineName(engine.display_name))} <Cmd>{recipe.tool}</Cmd> {s.needsFirst.after(recipe.vendor)}
          </>
        ) : (
          <>
            {s.runsInstaller.before(recipe.vendor)} <Cmd>{recipe.tool}</Cmd>
            {s.runsInstaller.after}
          </>
        )}
      </p>
      <CodeBlock label={s.installCommand}>{recipe.command}</CodeBlock>
      <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-[0.82rem]">
        <dt className="text-muted-foreground">{s.from}</dt>
        <dd>{recipe.vendor}</dd>
        <dt className="text-muted-foreground">{s.documentedAt}</dt>
        <dd className="min-w-0 truncate">
          <SourceLink href={recipe.source_url}>{hostOf(recipe.source_url)}</SourceLink>
        </dd>
      </dl>
      {recipe.mode === 'terminal' && <Alert tone="info">{s.terminalNote}</Alert>}
      {recipe.note && <p className="text-[0.82rem] text-muted-foreground">{recipe.note}</p>}
      {plan.simulated && <p className="text-[0.82rem] text-muted-foreground">{plan.message}</p>}
    </div>
  )
}

/** Install an engine's tool: consent, then the live output (E15-3). */
export function InstallFlow({ engine }: { engine: EngineOut }) {
  const t = useT()
  const s = t.settings.setup
  const install = useInstall(engine.id)
  const checking = useEngines((s) => !!s.health[engine.id]?.checking)
  const { plan, phase } = install
  const recipe = plan?.recipe ?? null
  const checkAgain = () => void useEngines.getState().check(engine.id)

  if (install.planError)
    return (
      <Alert>
        <p>
          {s.planFailed} {install.planError}
        </p>
        <Button size="sm" variant="outline" className="mt-2" onClick={() => void install.loadPlan()}>
          {t.common.retry}
        </Button>
      </Alert>
    )
  if (!plan)
    return (
      <div className="grid place-items-center py-6 text-muted-foreground" role="status">
        <Loader2 className="size-5 animate-spin" aria-label={s.loadingPlan} />
      </div>
    )
  if (plan.status === 'not_needed') return <p className="text-[0.88rem] text-muted-foreground">{plan.message}</p>
  if (plan.status === 'manual' || !recipe)
    return (
      <div className="space-y-2 text-[0.88rem] leading-relaxed">
        <p>{plan.message}</p>
        {plan.manual_url && <SourceLink href={plan.manual_url}>{s.openInstructions}</SourceLink>}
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
            {recipe.mode === 'terminal' ? s.openInstaller : s.installTool(recipe.tool)}
          </Button>
        </div>
      </div>
    )

  if (phase === 'terminal_opened' || phase === 'not_opened')
    return (
      <div className="space-y-3 text-[0.88rem] leading-relaxed">
        {phase === 'terminal_opened' ? (
          <p>{s.terminalOpened}</p>
        ) : (
          <>
            <p>{s.noTerminal}</p>
            <CodeBlock label={s.installCommand}>{recipe.command}</CodeBlock>
          </>
        )}
        <div className="flex justify-end gap-2">
          <Button size="sm" variant="ghost" onClick={install.reset}>
            {t.common.back}
          </Button>
          <Button size="sm" variant="outline" onClick={checkAgain} disabled={checking}>
            {checking && <Loader2 className="animate-spin" />} {s.checkAgain}
          </Button>
        </div>
      </div>
    )

  const running = phase === 'running' || phase === 'cancelling'
  const run = install.run?.recipe ?? recipe
  return (
    <div className="space-y-3">
      {running ? <Waiting>{s.installing(run.tool)}</Waiting> : phase === 'succeeded' ? <Done>{s.installed(run.tool)}</Done> : null}
      <InstallLog lines={install.lines} running={running} />
      {(phase === 'failed' || phase === 'timed_out' || phase === 'cancelled') && (
        <Alert tone={phase === 'cancelled' ? 'warn' : 'danger'}>
          <p>{install.message ?? s.notFinished}</p>
          <p className="mt-1 text-muted-foreground">
            {s.tryYourself} <SourceLink href={run.source_url}>{s.vendorInstructions(run.vendor)}</SourceLink>
          </p>
        </Alert>
      )}
      <div className="flex justify-end gap-2">
        {running && (
          <Button size="sm" variant="outline" onClick={() => void install.cancel()} disabled={phase === 'cancelling'}>
            {phase === 'cancelling' ? <Loader2 className="animate-spin" /> : <Square />} {s.cancelInstall}
          </Button>
        )}
        {(phase === 'failed' || phase === 'timed_out' || phase === 'cancelled') && (
          <Button size="sm" variant="outline" onClick={install.reset}>
            <RotateCcw /> {t.common.retry}
          </Button>
        )}
      </div>
    </div>
  )
}

/** The consent dialog of the Engines panel's "Install…" button. */
export function InstallDialog({ engine, open, onOpenChange }: { engine: EngineOut; open: boolean; onOpenChange: (open: boolean) => void }) {
  const s = useT().settings.setup
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>{s.installTitle(shortEngineName(engine.display_name))}</DialogTitle>
          <DialogDescription>{s.installDescription}</DialogDescription>
        </DialogHeader>
        {open && <InstallFlow engine={engine} />}
      </DialogContent>
    </Dialog>
  )
}

// ---------------------------------------------------------------- sign in

/** Sign in with the vendor's own tool, in a terminal window (E15-4). */
export function SignInFlow({ engine, onReady }: { engine: EngineOut; onReady?: () => void }) {
  const t = useT()
  const s = t.settings.setup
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

  if (phase === 'ready') return <Done>{s.signedIn(name)}</Done>

  if (phase === 'waiting')
    return (
      <div className="space-y-3 text-[0.88rem] leading-relaxed" role="group" aria-label={s.signInTo(name)}>
        {login?.opened ? (
          <p>
            {s.terminalOpenedSignIn} {login.instructions}
          </p>
        ) : (
          <>
            <p>
              {s.noTerminalSignIn} {login?.instructions}
            </p>
            {login && <CodeBlock label={s.signInCommand}>{login.command}</CodeBlock>}
          </>
        )}
        <Waiting>{s.waiting}</Waiting>
        <div className="flex flex-wrap justify-end gap-2">
          <Button size="sm" variant="ghost" onClick={signIn.cancel}>
            {t.common.cancel}
          </Button>
          <Button size="sm" variant="outline" onClick={() => void signIn.checkNow()} disabled={signIn.checking}>
            {signIn.checking && <Loader2 className="animate-spin" />} {s.checkAgain}
          </Button>
        </div>
      </div>
    )

  return (
    <div className="space-y-3 text-[0.88rem] leading-relaxed" role="group" aria-label={s.signInTo(name)}>
      {phase === 'timed_out' ? (
        <Alert tone="warn">{s.timedOut}</Alert>
      ) : (
        <p>
          {s.signInBefore[engine.id] ?? s.signInGeneric} {s.neverSees}
        </p>
      )}
      {signIn.error && <Alert>{signIn.error}</Alert>}
      <div className="flex flex-wrap justify-end gap-2">
        {phase === 'timed_out' && (
          <Button size="sm" variant="outline" onClick={() => void signIn.checkNow()} disabled={signIn.checking}>
            {signIn.checking && <Loader2 className="animate-spin" />} {s.checkAgain}
          </Button>
        )}
        <Button size="sm" onClick={() => void signIn.open()} disabled={phase === 'opening'}>
          {phase === 'opening' ? <Loader2 className="animate-spin" /> : <LogIn />} {s.openSignIn}
        </Button>
      </div>
    </div>
  )
}

// ---------------------------------------------------------------- start Ollama

/**
 * "Start Ollama" when it is installed but not running (`can_start` in its health): the app
 * opens Ollama's own program, then waits until it answers. When it cannot (Ollama's Linux
 * service needs `sudo`), the command to run is shown instead.
 */
export function StartFlow({ engine }: { engine: EngineOut }) {
  const t = useT()
  const s = t.settings.setup
  const start = useStart(engine.id)
  const { phase, answer } = start

  if (phase === 'running') return <Done>{s.ollamaStarted}</Done>
  if (phase === 'waiting') return <Waiting>{s.startingOllama}</Waiting>
  return (
    <div className="space-y-3 text-[0.88rem] leading-relaxed" role="group" aria-label={s.startOllama}>
      {phase === 'not_started' && answer ? (
        <>
          <Alert tone="warn">{answer.message}</Alert>
          <CodeBlock label={s.startCommand}>{answer.command}</CodeBlock>
        </>
      ) : phase === 'timed_out' ? (
        <Alert tone="warn">{s.startTimedOut}</Alert>
      ) : (
        <p>{s.startBefore}</p>
      )}
      {start.error && <Alert>{start.error}</Alert>}
      <div className="flex flex-wrap justify-end gap-2">
        {phase === 'timed_out' && (
          <Button size="sm" variant="outline" onClick={() => void start.checkNow()} disabled={start.checking}>
            {start.checking && <Loader2 className="animate-spin" />} {s.checkAgain}
          </Button>
        )}
        <Button size="sm" onClick={() => void start.start()} disabled={phase === 'starting'}>
          {phase === 'starting' ? <Loader2 className="animate-spin" /> : <Play />} {s.startOllama}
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
  const s = useT().settings.setup
  const { phase, progress } = pull
  const value = percent(progress?.completed, progress?.total)
  return (
    <div className="space-y-2">
      <Waiting>{s.downloading(name)}</Waiting>
      <div
        role="progressbar"
        aria-label={s.downloadingLabel(name)}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={value ?? undefined}
        className="h-1.5 overflow-hidden rounded-full bg-foreground/[0.08]"
      >
        <div className="h-full rounded-full bg-primary transition-[width] duration-300" style={{ width: `${value ?? 0}%` }} />
      </div>
      <p className="text-[0.8rem] text-muted-foreground tabular">
        {progress?.status ?? s.starting}
        {value !== null && ` · ${value}%`}
      </p>
      <div className="flex justify-end">
        <Button size="sm" variant="outline" onClick={() => void pull.cancel()} disabled={phase === 'cancelling'}>
          {phase === 'cancelling' ? <Loader2 className="animate-spin" /> : <Square />} {s.cancelDownload}
        </Button>
      </div>
    </div>
  )
}

/** Any model by name: "Download a model" with a field, and a link to the Ollama library to pick one. */
function PullForm({ onStart }: { onStart: (name: string) => void }) {
  const s = useT().settings.setup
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
          {s.downloadModel}
        </label>
        {/* Always shown: where to find the names (and sizes) of the models Ollama offers. */}
        <span className="text-[0.8rem]">
          <SourceLink href={OLLAMA_LIBRARY}>{s.seeModels}</SourceLink>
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
          <Download /> {s.download}
        </Button>
      </div>
      <p className="text-[0.8rem] text-muted-foreground">
        {name !== '' && !valid ? (
          s.badModelName
        ) : (
          <>
            {s.modelHelp.before} <Cmd>qwen3:8b</Cmd>
            {s.modelHelp.after}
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
  const t = useT()
  const s = t.settings.setup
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
    return <PullProgressView pull={pull} name={pull.name ?? recommended?.name ?? s.theModel} />
  }

  if (pull.recommendedError)
    return (
      <div className="space-y-3">
        <Alert>
          <p>
            {s.recommendedFailed} {pull.recommendedError}
          </p>
          <Button size="sm" variant="outline" className="mt-2" onClick={() => void pull.loadRecommended()}>
            {t.common.retry}
          </Button>
        </Alert>
        {custom && <PullForm onStart={(name) => void pull.start(name)} />}
      </div>
    )
  if (!recommended)
    return (
      <div className="grid place-items-center py-4 text-muted-foreground" role="status">
        <Loader2 className="size-4 animate-spin" aria-label={s.loadingRecommended} />
      </div>
    )

  if (recommended.installed === null)
    return (
      <div className="space-y-2 text-[0.88rem]">
        <Alert tone="warn">{s.ollamaNotRunning}</Alert>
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
            {checking && <Loader2 className="animate-spin" />} {s.checkAgain}
          </Button>
        </div>
      </div>
    )

  const name = pull.name ?? recommended.name
  const stopped = (phase === 'failed' || phase === 'cancelled') && (
    <Alert tone={phase === 'failed' ? 'danger' : 'warn'}>{pull.message ?? s.downloadStopped}</Alert>
  )

  if (!custom) {
    if (installed || phase === 'succeeded') return <Done>{s.readyWith(name)}</Done>
    return (
      <div className="space-y-3 text-[0.88rem] leading-relaxed">
        <p>
          {s.needsModel} {s.suggest} <Cmd>{recommended.name}</Cmd> {s.about(recommended.size)} {recommended.description}
        </p>
        {stopped}
        <div className="flex justify-end">
          <Button size="sm" onClick={() => void pull.start(recommended.name)}>
            <Download /> {s.downloadName(recommended.name)}
          </Button>
        </div>
      </div>
    )
  }

  // Settings → Engines: the last download's outcome, the recommended model, then any model.
  const offerRecommended = !installed && !(phase === 'succeeded' && pull.name === recommended.name)
  return (
    <div className="space-y-3 text-[0.88rem] leading-relaxed">
      {phase === 'succeeded' && <Done>{s.downloadedChoose(name)}</Done>}
      {stopped}
      {offerRecommended ? (
        <div className="space-y-2">
          <p>
            {s.suggest} <Cmd>{recommended.name}</Cmd> {s.about(recommended.size)} {recommended.description}
          </p>
          <div className="flex justify-end">
            <Button size="sm" onClick={() => void pull.start(recommended.name)}>
              <Download /> {s.downloadName(recommended.name)}
            </Button>
          </div>
        </div>
      ) : (
        installed && (
          <p className="text-[0.8rem] text-muted-foreground">
            {s.recommendedInstalled.before} <Cmd>{recommended.name}</Cmd>
            {s.recommendedInstalled.after}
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
  const s = useT().settings.setup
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
          <p>{s.toInstall}</p>
          <CodeBlock label={s.installCommand}>{recipe.documented_command}</CodeBlock>
          <p className="text-muted-foreground">
            {s.documentedBy(recipe.vendor)} <SourceLink href={recipe.source_url}>{hostOf(recipe.source_url)}</SourceLink>
          </p>
        </>
      )}
      {notInstalled && plan?.status === 'manual' && plan.manual_url && <SourceLink href={plan.manual_url}>{s.installInstructions}</SourceLink>}
      <p className="text-muted-foreground">
        <WithCommands text={health?.hint ?? engine.setup_hint} />
      </p>
    </div>
  )
}

// ---------------------------------------------------------------- the card's actions

/** The setup actions of one engine card in Settings → Engines. */
export function EngineSetupActions({ engine, panel }: { engine: EngineOut; panel: SettingsPanel }) {
  const s = useT().settings.setup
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
    if (answer?.status === 'ok') toast(getT().settings.setup.isReady(engine.display_name))
  }

  return (
    <div className="space-y-3">
      {/* The API key field shows its own "Test connection" result. */}
      {result && status !== 'ok' && !apiKey && (
        <Alert tone="warn">
          <p>{result.message ?? HEALTH_TEXT[result.status].label}</p>
        </Alert>
      )}
      {signingIn && (status === 'auth_required' || status === 'ok') && (
        <SignInFlow engine={engine} onReady={() => toast(getT().settings.setup.isReady(engine.display_name))} />
      )}
      {/* Ollama is installed but not running: start it. */}
      {result?.can_start && <StartFlow engine={engine} />}
      {/* Ollama runs (with or without a model): download the recommended model or any other. */}
      {engine.id === 'ollama' && ((status === 'error' && !result?.can_start) || status === 'ok') && <ModelDownload custom />}
      <div className={cn('flex flex-wrap items-center gap-2', status === null && !apiKey && 'justify-between')}>
        {status === null && !apiKey && <p className="text-[0.85rem] text-muted-foreground">{s.notCheckedYet}</p>}
        <div className="flex flex-wrap items-center gap-2">
          {status === 'not_installed' && (
            <Button size="sm" onClick={() => setInstalling(true)}>
              <Download /> {s.install}
            </Button>
          )}
          {!apiKey && (
            <Button size="sm" variant="outline" onClick={() => void check()} disabled={checking}>
              {checking && <Loader2 className="animate-spin" />} {status === null ? s.checkNow : s.checkAgain}
            </Button>
          )}
          {status !== 'ok' && engine.id !== 'fake' && (
            <Button size="sm" variant="ghost" aria-expanded={fallback} onClick={() => setFallback((v) => !v)}>
              {fallback ? s.hideCommand : s.showCommand}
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
