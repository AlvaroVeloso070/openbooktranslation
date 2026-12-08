/**
 * The first-run assistant (E15-6): a short dialog that gets one engine ready.
 *
 * Welcome → which AI the user already has (cards with each engine's live status; ready ones
 * are marked, and one is preselected) → install its tool (the consent and live log of
 * `InstallFlow`) → sign in (the vendor's sign-in window, the API key field, or Ollama's model
 * download) → meaning checks (where the embedding model runs, with its download; saved in
 * `pipeline_defaults` with the free checks on, E17) → the update question (ADR 0011, stored in
 * `updates.auto`) → done (use the engine for new books, and add a first book).
 *
 * When the in-app model needs the `embed` add-on, the meaning step queues its install (ADR 0019):
 * it runs when the assistant finishes, after any model download, and restarts the app once.
 *
 * Every step can be skipped, and steps that do not apply are passed over (`steps.ts`). Finishing
 * or closing the assistant sets `onboarding_completed`, so it does not open by itself again; it
 * can be reopened from Settings → Engines and the command palette.
 */
import { ArrowLeft, BookOpenCheck, Check, FilePlus2, Loader2 } from 'lucide-react'
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { InterfaceLanguage } from '@/components/InterfaceLanguage'
import { Switch } from '@/components/ui/switch'
import { InstallFlow, ModelDownload, SignInFlow, StartFlow } from '@/features/engineSetup/EngineSetupActions'
import { SIGN_IN_ENGINES } from '@/features/engineSetup/setupApi'
import { ApiKeyField } from '@/features/settings/ApiKeyField'
import { HEALTH_TEXT } from '@/features/settings/labels'
import { EmbeddingModelState, type DeferredInstall } from '@/features/settings/panels/EmbeddingsGroup'
import { Alert, WithCommands } from '@/features/settings/parts'
import type { SettingsIn } from '@/features/settings/settingsApi'
import { useEmbeddings, type Download } from '@/features/settings/useEmbeddings'
import { installAddon } from '@/features/system/addons'
import { systemApi } from '@/features/system/systemApi'
import { useT, type Messages } from '@/i18n'
import { reportError } from '@/lib/api/client'
import { getPath, setPath, type Json } from '@/lib/pipelineDefaults'
import type { EngineOut, HealthStatus } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { defaultEngine, useAppSettings } from '@/stores/appSettings'
import { HEALTH_TTL_MS, shortEngineName, useEngines } from '@/stores/engines'
import { pickBookFile, useUi } from '@/stores/ui'
import { CHOICES, MEANING_CHOICES, nextStep, preselect, STEPS, suggestMeaning, type MeaningChoice, type StepId } from './steps'

/** The status pill's words for an engine (Ollama's "error" is usually a missing model). */
function statusText(t: Messages, engineId: string, status: HealthStatus | null, checking: boolean, canStart = false) {
  const words = t.onboarding.status
  if (checking) return { label: words.checking, tone: 'text-muted-foreground bg-foreground/[0.06]' }
  if (status === null) return { label: words.notChecked, tone: 'text-faint bg-foreground/[0.04]' }
  if (engineId === 'ollama' && status === 'error' && !canStart) return { label: words.needsModel, tone: HEALTH_TEXT.auth_required.tone }
  return HEALTH_TEXT[status]
}

function useStatus(engineId: string | null) {
  const entry = useEngines((s) => (engineId ? s.health[engineId] : undefined))
  return { status: entry?.result?.status ?? null, checking: !!entry?.checking, result: entry?.result ?? null }
}

function StepHeading({ children, sub }: { children: ReactNode; sub?: ReactNode }) {
  return (
    <div className="space-y-1">
      <h3 className="font-book text-xl leading-tight outline-none" tabIndex={-1} data-step-heading>
        {children}
      </h3>
      {sub && <p className="text-[0.88rem] leading-relaxed text-muted-foreground">{sub}</p>}
    </div>
  )
}

function Progress({ current }: { current: StepId }) {
  const t = useT().onboarding
  const index = STEPS.findIndex((s) => s.id === current)
  return (
    <div className="flex items-center gap-3">
      <ol className="flex items-center gap-1.5" aria-label={t.stepsLabel}>
        {STEPS.map((step, i) => (
          <li key={step.id} aria-current={i === index ? 'step' : undefined} className="flex items-center">
            <span
              className={cn(
                'block h-1.5 rounded-full transition-all duration-300',
                i === index ? 'w-6 bg-primary' : i < index ? 'w-1.5 bg-primary/60' : 'w-1.5 bg-foreground/15',
              )}
              aria-hidden
            />
            <span className="sr-only">{t.steps[step.id]}</span>
          </li>
        ))}
      </ol>
      <span aria-hidden className="text-[0.78rem] text-muted-foreground tabular">
        {t.stepOf(index + 1, STEPS.length)}
      </span>
    </div>
  )
}

// ---------------------------------------------------------------- cards (steps 2 and 5)

/** A choice of a step: a radio drawn as a card, with something on its right (a status pill). */
function RadioCard({
  name,
  value,
  title,
  text,
  checked,
  onPick,
  aside,
  testId,
}: {
  name: string
  value: string
  title: string
  text: string
  checked: boolean
  onPick: () => void
  aside?: ReactNode
  testId: string
}) {
  return (
    <label
      className={cn(
        'flex cursor-pointer items-center gap-3 rounded-xl border px-4 py-3 transition-colors has-[input:focus-visible]:ring-2 has-[input:focus-visible]:ring-ring',
        checked ? 'border-primary/60 bg-primary/[0.06]' : 'border-border hover:bg-foreground/[0.03]',
      )}
      data-testid={testId}
    >
      <input type="radio" name={name} value={value} checked={checked} onChange={onPick} className="sr-only" />
      <span
        className={cn(
          'grid size-4 shrink-0 place-items-center rounded-full border',
          checked ? 'border-primary bg-primary text-primary-foreground' : 'border-foreground/30',
        )}
        aria-hidden
      >
        {checked && <span className="size-1.5 rounded-full bg-current" />}
      </span>
      <span className="min-w-0 flex-1">
        <span className="block text-[0.92rem]">{title}</span>
        <span className="block text-[0.8rem] leading-snug text-muted-foreground">{text}</span>
      </span>
      {aside}
    </label>
  )
}

// ---------------------------------------------------------------- step 2

function ChoiceCard({ engine, title, text, checked, onPick }: { engine: EngineOut; title: string; text: string; checked: boolean; onPick: () => void }) {
  const t = useT()
  const { status, checking, result } = useStatus(engine.id)
  const pill = statusText(t, engine.id, status, checking, !!result?.can_start)
  return (
    <RadioCard
      name="onboarding-engine"
      value={engine.id}
      title={title}
      text={text}
      checked={checked}
      onPick={onPick}
      testId={`choice-${engine.id}`}
      aside={
        <span className={cn('flex shrink-0 items-center gap-1 rounded-full px-2 py-0.5 text-[0.75rem]', pill.tone)}>
          {status === 'ok' && !checking && <Check className="size-3" aria-hidden />}
          {pill.label}
        </span>
      }
    />
  )
}

function ChooseStep({ engines, picked, onPick }: { engines: EngineOut[]; picked: string | null; onPick: (id: string) => void }) {
  const t = useT().onboarding
  const choices = CHOICES.flatMap((c) => {
    const engine = engines.find((e) => e.id === c.engine)
    return engine ? [{ ...c, ...t.choices[c.engine], info: engine }] : []
  })
  return (
    <div className="space-y-4">
      <StepHeading sub={t.choose.sub}>{t.choose.title}</StepHeading>
      <fieldset className="space-y-2">
        <legend className="sr-only">{t.choose.legend}</legend>
        {choices.map((c) => (
          <ChoiceCard key={c.engine} engine={c.info} title={c.title} text={c.text} checked={picked === c.engine} onPick={() => onPick(c.engine)} />
        ))}
      </fieldset>
    </div>
  )
}

// ---------------------------------------------------------------- step 4

function SignInStep({ engine, onModel }: { engine: EngineOut; onModel: (name: string) => void }) {
  const t = useT()
  const words = t.onboarding.signin
  const { status, checking, result } = useStatus(engine.id)
  const name = shortEngineName(engine.display_name)
  // Once shown, the sign-in stays: it says "Signed in" when the engine turns ready.
  const [signingIn, setSigningIn] = useState(false)
  if (status === 'auth_required' && !signingIn && SIGN_IN_ENGINES.has(engine.id)) setSigningIn(true)
  const [downloading, setDownloading] = useState(false)
  const canStart = !!result?.can_start
  if (status === 'error' && !canStart && !downloading && engine.id === 'ollama') setDownloading(true)
  let body: ReactNode
  if (engine.id === 'anthropic-api') body = <ApiKeyField />
  else if (canStart) body = <StartFlow engine={engine} />
  else if (signingIn && (status === 'auth_required' || status === 'ok')) body = <SignInFlow engine={engine} />
  else if (downloading && (status === 'error' || status === 'ok')) body = <ModelDownload onModel={onModel} />
  else if (status === 'ok')
    body = (
      <p className="flex items-center gap-2 text-[0.88rem] text-ok" role="status">
        <Check className="size-4" aria-hidden /> {words.ready(name)}
      </p>
    )
  else
    body = (
      <div className="space-y-3">
        <Alert tone="warn">
          <p>{result?.message ?? words.notReady(name)}</p>
          {result?.hint && (
            <p className="mt-1 text-muted-foreground">
              <WithCommands text={result.hint} />
            </p>
          )}
        </Alert>
        <div className="flex justify-end">
          <Button size="sm" variant="outline" disabled={checking} onClick={() => void useEngines.getState().check(engine.id)}>
            {checking && <Loader2 className="animate-spin" />} {t.settings.setup.checkAgain}
          </Button>
        </div>
      </div>
    )
  const title = engine.id === 'anthropic-api' ? words.apiKeyTitle : engine.id === 'ollama' ? words.ollamaTitle : words.signInTo(name)
  const sub = engine.id === 'anthropic-api' ? words.apiKeySub : engine.id === 'ollama' ? words.ollamaSub : words.vendorSub
  return (
    <div className="space-y-4">
      <StepHeading sub={sub}>{title}</StepHeading>
      {body}
    </div>
  )
}

// ---------------------------------------------------------------- step 5

function MeaningStep({
  choice,
  onPick,
  embeddings,
  deferInstall,
}: {
  choice: MeaningChoice | null
  onPick: (choice: MeaningChoice) => void
  embeddings: ReturnType<typeof useEmbeddings>
  deferInstall: DeferredInstall
}) {
  const t = useT()
  const words = t.onboarding.meaning
  const { status } = embeddings
  const model = choice === 'onnx' ? (status?.onnx_models.find((m) => m.default)?.name ?? null) : choice === 'ollama' ? (status?.ollama_default ?? null) : null
  return (
    <div className="space-y-4">
      <StepHeading sub={words.sub}>{words.title}</StepHeading>
      <fieldset className="space-y-2">
        <legend className="sr-only">{words.legend}</legend>
        {MEANING_CHOICES.map((value) => (
          <RadioCard
            key={value}
            name="onboarding-meaning"
            value={value}
            title={words.choices[value].title}
            text={words.choices[value].text}
            checked={choice === value}
            onPick={() => onPick(value)}
            testId={`meaning-${value}`}
            aside={
              value === 'onnx' && <span className="shrink-0 rounded-full bg-primary/15 px-2 py-0.5 text-[0.75rem] text-foreground">{words.recommended}</span>
            }
          />
        ))}
      </fieldset>
      {status && model && (choice === 'onnx' || choice === 'ollama') && (
        <div className="space-y-3 rounded-xl border border-border bg-card/50 px-4 py-3" data-testid="meaning-model">
          <EmbeddingModelState provider={choice} model={model} status={status} embeddings={embeddings} deferInstall={deferInstall} />
        </div>
      )}
    </div>
  )
}

// ---------------------------------------------------------------- the dialog

const DOWNLOADING: Download['phase'][] = ['starting', 'running', 'cancelling']
const WAIT_MS = 500

/** Resolve once no model download runs (installing the add-on restarts the app, which would stop it). */
async function downloadsDone(download: { current: Download }): Promise<void> {
  while (DOWNLOADING.includes(download.current.phase)) await new Promise((resolve) => setTimeout(resolve, WAIT_MS))
}

export default function OnboardingDialog() {
  const t = useT()
  const engines = useEngines((s) => s.engines)
  const settings = useAppSettings((s) => s.settings)
  const presets = useAppSettings((s) => s.presets)
  const [step, setStep] = useState<StepId>('welcome')
  const [history, setHistory] = useState<StepId[]>([])
  const [picked, setPicked] = useState<string | null>(null)
  const touched = useRef(false)
  const [model, setModel] = useState<string | null>(null)
  const [useForNew, setUseForNew] = useState(true)
  const [saving, setSaving] = useState<null | 'updates' | 'meaning' | 'finish'>(null)
  const embeddings = useEmbeddings()
  const [installEmbed, setInstallEmbed] = useState(true)
  const download = useRef(embeddings.download)
  useEffect(() => {
    download.current = embeddings.download
  }, [embeddings.download])
  const [meaningPicked, setMeaningPicked] = useState<MeaningChoice | null>(null)
  const currentProvider = getPath(settings?.pipeline_defaults, 'embeddings.provider') as string | undefined
  const meaning = meaningPicked ?? suggestMeaning(currentProvider, embeddings.status)
  const content = useRef<HTMLDivElement>(null)
  const first = useRef(true)
  const chosen = engines.find((e) => e.id === picked) ?? null
  const { status, checking } = useStatus(picked)
  const health = useEngines((s) => s.health)
  const updatesAnswered = settings ? settings.updates?.auto !== null && settings.updates?.auto !== undefined : false
  const current = defaultEngine({ settings, presets }).id

  useEffect(() => {
    void useEngines.getState().load()
  }, [])

  // Step 2 shows each engine's live status: check them all (reusing a result of the last minute).
  useEffect(() => {
    if (step !== 'choose') return
    for (const c of CHOICES) void useEngines.getState().check(c.engine, HEALTH_TTL_MS)
  }, [step])

  // Preselect a ready engine once the statuses are in, unless the user picked one.
  useEffect(() => {
    if (touched.current || picked !== null) return
    const statuses = Object.fromEntries(CHOICES.map((c) => [c.engine, health[c.engine]?.result?.status ?? null]))
    const ready = preselect(statuses, settings?.default_engine ?? null)
    // eslint-disable-next-line react/set-state-in-effect
    if (ready) setPicked(ready)
  }, [health, picked, settings?.default_engine])

  // Keyboard and screen-reader users land on the new step's heading.
  useEffect(() => {
    if (first.current) {
      first.current = false
      return
    }
    content.current?.querySelector<HTMLElement>('[data-step-heading]')?.focus()
  }, [step])

  const go = (target: StepId) => {
    setHistory((h) => [...h, step])
    setStep(target)
  }
  const next = () => go(nextStep(step, { engine: picked, status, updatesAnswered }))
  const back = () => {
    const previous = history.at(-1)
    if (!previous) return
    setHistory((h) => h.slice(0, -1))
    setStep(previous)
  }

  const close = () => useUi.getState().set({ onboardingOpen: false })

  /** Closing (or "Not now") also counts as done: the assistant does not open by itself again. */
  const dismiss = () => {
    close()
    if (settings?.onboarding_completed) return
    useAppSettings
      .getState()
      .save({ onboarding_completed: true })
      .catch((e: unknown) => reportError(e))
  }

  const modelFor = async (engineId: string): Promise<string | null> => {
    if (settings?.default_engine === engineId && settings.default_model) return settings.default_model
    if (engineId === 'ollama' && model) return model
    const list = await useEngines.getState().loadModels(engineId)
    return list?.models.find((m) => m.default)?.id ?? list?.models[0]?.id ?? null
  }

  /** The queued `embed` install applies: the in-app model is the saved choice and the add-on is missing. */
  const embedQueued = () => {
    const provider = getPath(useAppSettings.getState().settings?.pipeline_defaults, 'embeddings.provider')
    return installEmbed && provider === 'onnx' && embeddings.status?.extra_installed === false
  }

  /** Install the queued add-on, if this copy of the app can; the app then restarts. */
  const installQueued = async (): Promise<boolean> => {
    const addons = await systemApi.addons({ toast: false }).catch(() => null)
    if (!addons?.can_install || addons.addons.find((a) => a.name === 'embed')?.installed !== false) return false
    await downloadsDone(download)
    return installAddon('embed')
  }

  const finish = async (thenAddBook: boolean) => {
    const queued = embedQueued()
    // First, while the click still counts as the user's; not when the app is about to restart.
    if (thenAddBook && !queued) pickBookFile()
    setSaving('finish')
    const patch: SettingsIn = { onboarding_completed: true }
    if (chosen && useForNew) {
      patch.default_engine = chosen.id
      patch.default_model = await modelFor(chosen.id)
    }
    try {
      await useAppSettings.getState().save(patch)
      if (queued && (await installQueued())) return
    } catch (e) {
      reportError(e)
    } finally {
      setSaving(null)
    }
    close()
  }

  const answerUpdates = async (auto: boolean) => {
    setSaving('updates')
    try {
      await useAppSettings.getState().save({ updates: { auto } })
      go(nextStep('updates', { engine: picked, status, updatesAnswered: true }))
    } catch (e) {
      reportError(e)
    } finally {
      setSaving(null)
    }
  }

  /** Save the meaning checks for new books (with the free checks on, which run them), then go on. */
  const answerMeaning = async () => {
    if (meaning === null || meaning === currentProvider || (meaning === 'none' && currentProvider === undefined)) return next()
    setSaving('meaning')
    let defaults = (settings?.pipeline_defaults ?? {}) as Json
    defaults = setPath(defaults, 'embeddings', { provider: meaning, model: null })
    if (meaning !== 'none') defaults = setPath(defaults, 'stages.review.enabled', true)
    try {
      await useAppSettings.getState().save({ pipeline_defaults: defaults })
      next()
    } catch (e) {
      reportError(e)
    } finally {
      setSaving(null)
    }
  }

  // Whether the step's goal is reached: the footer then says Continue rather than Skip.
  const reached =
    step === 'choose'
      ? picked !== null
      : step === 'install'
        ? status !== null && status !== 'not_installed'
        : step === 'signin'
          ? status === 'ok'
          : step === 'meaning'
            ? meaning !== null
            : false
  const name = chosen ? shortEngineName(chosen.display_name) : null

  let body: ReactNode
  if (step === 'welcome')
    body = (
      <div className="space-y-4">
        <BookOpenCheck className="size-9 text-primary" strokeWidth={1.4} aria-hidden />
        <StepHeading>{t.onboarding.welcome.title}</StepHeading>
        <div className="space-y-2 rounded-xl border border-border bg-card/50 px-4 py-3">
          <p className="text-[0.85rem] leading-relaxed text-muted-foreground">{t.onboarding.welcome.language}</p>
          <InterfaceLanguage />
        </div>
        <div className="space-y-2 text-[0.92rem] leading-relaxed">
          <p>{t.onboarding.welcome.intro}</p>
          <p className="text-muted-foreground">{t.onboarding.welcome.engines}</p>
        </div>
      </div>
    )
  else if (step === 'choose')
    body = (
      <ChooseStep
        engines={engines}
        picked={picked}
        onPick={(id) => {
          touched.current = true
          setPicked(id)
        }}
      />
    )
  else if (step === 'install' && chosen)
    body = (
      <div className="space-y-4">
        <StepHeading sub={t.onboarding.install.sub}>{t.onboarding.install.title(name ?? '')}</StepHeading>
        <InstallFlow engine={chosen} />
      </div>
    )
  else if (step === 'signin' && chosen) body = <SignInStep engine={chosen} onModel={setModel} />
  else if (step === 'meaning')
    body = <MeaningStep choice={meaning} onPick={setMeaningPicked} embeddings={embeddings} deferInstall={{ on: installEmbed, onChange: setInstallEmbed }} />
  else if (step === 'updates')
    body = (
      <div className="space-y-4">
        <StepHeading sub={`${t.settings.updatePrivacy} ${t.onboarding.updates.sub}`}>{t.settings.about.askAuto}</StepHeading>
        <div className="flex flex-wrap gap-2" role="group" aria-label={t.settings.about.autoGroup}>
          <Button onClick={() => void answerUpdates(true)} disabled={saving !== null}>
            {t.settings.about.yesDaily}
          </Button>
          <Button variant="outline" onClick={() => void answerUpdates(false)} disabled={saving !== null}>
            {t.settings.about.noAsk}
          </Button>
        </div>
      </div>
    )
  else
    body = (
      <div className="space-y-4">
        <StepHeading sub={t.onboarding.done.sub}>{t.onboarding.done.title}</StepHeading>
        {chosen ? (
          <div className="space-y-3 rounded-xl border border-border bg-card/50 px-4 py-3">
            <div className="flex items-center justify-between gap-4">
              <label htmlFor="onboarding-default" className="text-[0.92rem]">
                {t.onboarding.done.useFor(name ?? '')}
              </label>
              <Switch id="onboarding-default" checked={useForNew} onCheckedChange={setUseForNew} />
            </div>
            {status !== 'ok' && <p className="text-[0.82rem] leading-relaxed text-muted-foreground">{t.onboarding.done.notReady(name ?? '')}</p>}
          </div>
        ) : (
          <p className="text-[0.88rem] text-muted-foreground">
            {t.onboarding.done.noEngine(shortEngineName(engines.find((e) => e.id === current)?.display_name ?? current))}
          </p>
        )}
      </div>
    )

  const footer =
    step === 'welcome' ? (
      <>
        <Button variant="ghost" onClick={dismiss}>
          {t.onboarding.footer.notNow}
        </Button>
        <Button onClick={next}>{t.onboarding.footer.start}</Button>
      </>
    ) : step === 'done' ? (
      <>
        <Button variant="outline" onClick={() => void finish(false)} disabled={saving !== null}>
          {saving === 'finish' && <Loader2 className="animate-spin" />} {t.onboarding.footer.finish}
        </Button>
        <Button onClick={() => void finish(true)} disabled={saving !== null}>
          <FilePlus2 /> {t.onboarding.footer.addBook}
        </Button>
      </>
    ) : step === 'meaning' ? (
      <Button variant={reached ? 'default' : 'outline'} onClick={() => void answerMeaning()} disabled={saving !== null}>
        {saving === 'meaning' && <Loader2 className="animate-spin" />} {reached ? t.common.continue : t.onboarding.footer.skip}
      </Button>
    ) : (
      <Button variant={reached ? 'default' : 'outline'} onClick={next} disabled={step === 'choose' && picked !== null && (checking || status === null)}>
        {reached ? t.common.continue : t.onboarding.footer.skip}
      </Button>
    )

  return (
    <Dialog open onOpenChange={(o) => !o && dismiss()}>
      <DialogContent className="flex max-h-[min(44rem,calc(100vh-3rem))] flex-col gap-0 p-0 sm:max-w-xl" onInteractOutside={(e) => e.preventDefault()}>
        <div className="flex items-center gap-3 border-b border-border px-6 py-3 pr-12">
          <DialogTitle className="text-[0.92rem] font-semibold">{t.onboarding.title}</DialogTitle>
          <DialogDescription className="sr-only">{t.onboarding.description}</DialogDescription>
        </div>
        <div ref={content} className="min-h-0 flex-1 overflow-y-auto px-6 py-5" data-testid={`onboarding-step-${step}`}>
          {body}
        </div>
        <div className="flex items-center gap-2 border-t border-border bg-muted/40 px-6 py-3">
          {history.length > 0 && step !== 'welcome' ? (
            <Button variant="ghost" size="sm" onClick={back}>
              <ArrowLeft /> {t.common.back}
            </Button>
          ) : null}
          <div className="mr-auto pl-1">
            <Progress current={step} />
          </div>
          {footer}
        </div>
      </DialogContent>
    </Dialog>
  )
}
