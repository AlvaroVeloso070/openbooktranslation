/**
 * Engines: one card per engine with its status (checked on demand), the actions that set it up,
 * its models and which one new books use (`default_engine`/`default_model`, also chosen at the top
 * of Translation; the default engine's model shows in its card's header). The setup actions
 * (`EngineSetupActions`, E15-6) install the vendor's tool after showing its command, open the
 * vendor's sign-in in a terminal window, download Ollama models (the suggested one, or any by
 * name), and show the commands to run by hand; OpenBookTranslation never handles the credentials of subscription and CLI engines
 * (ADR 0002, ADR 0012). The Anthropic API card holds the API key field. "Set up an engine…"
 * opens the first-run assistant again.
 */
import { ChevronDown, Loader2, Sparkles } from 'lucide-react'
import { AnimatePresence, motion } from 'motion/react'
import { useEffect, useState } from 'react'
import { toast } from 'sonner'
import { EngineSetupActions } from '@/features/engineSetup/EngineSetupActions'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { getT, useT } from '@/i18n'
import type { EngineOut } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { defaultEngine, useAppSettings } from '@/stores/appSettings'
import { modelName, useEngines } from '@/stores/engines'
import { useServer } from '@/stores/server'
import { useUi } from '@/stores/ui'
import { ApiKeyField } from '../ApiKeyField'
import { engineKind, HEALTH_TEXT } from '../labels'
import { Alert, Lead, SettingsGate } from '../parts'
import { useSettingsPanel, type SettingsPanel } from '../useSettingsPanel'

export function EnginesPanel() {
  const t = useT()
  const e = t.settings.engines
  const engines = useEngines((s) => s.engines)
  const status = useEngines((s) => s.status)
  const override = useServer((s) => s.health?.engine_override)
  const focus = useUi((s) => s.settingsEngine)
  const panel = useSettingsPanel()
  const presets = useAppSettings((s) => s.presets)
  const current = defaultEngine({ settings: panel.settings, presets })
  // Until the user opens or closes a card, the focused engine (or the default one) is open.
  const [chosen, setChosen] = useState<string | null | undefined>(focus ?? undefined)
  const open = chosen === undefined ? current.id : chosen

  useEffect(() => {
    void useEngines.getState().load()
  }, [])
  // For the default engine's model name in its card's header.
  useEffect(() => {
    void useEngines.getState().loadModels(current.id)
  }, [current.id])

  // The fake engine is for tests and demos: listed only when it is in use.
  const shown = engines.filter((e) => e.id !== 'fake' || override === 'fake' || current.id === 'fake')

  return (
    <>
      <div className="flex items-start justify-between gap-4">
        <Lead>{e.lead}</Lead>
        <Button size="sm" variant="outline" className="shrink-0" onClick={() => useUi.getState().set({ settingsOpen: false, onboardingOpen: true })}>
          <Sparkles /> {e.setUp}
        </Button>
      </div>
      <SettingsGate panel={panel}>
        {status === 'error' && engines.length === 0 ? (
          <Alert>
            <p>{e.listFailed}</p>
            <Button size="sm" variant="outline" className="mt-2" onClick={() => void useEngines.getState().load()}>
              {t.common.retry}
            </Button>
          </Alert>
        ) : engines.length === 0 ? (
          <div className="grid place-items-center py-8 text-muted-foreground" role="status">
            <Loader2 className="size-5 animate-spin" aria-label={e.loading} />
          </div>
        ) : (
          <div className="divide-y divide-border rounded-xl border border-border bg-card/50">
            {shown.map((engine) => (
              <EngineCard
                key={engine.id}
                engine={engine}
                panel={panel}
                expanded={open === engine.id}
                onToggle={() => setChosen(open === engine.id ? null : engine.id)}
                isDefault={current.id === engine.id}
                defaultModel={current.id === engine.id ? current.model : null}
                onUse={(model) => panel.save({ default_engine: engine.id, default_model: model }, ['default_engine', 'default_model'])}
              />
            ))}
          </div>
        )}
        {panel.formError && (
          <Alert>
            <p>{panel.formError}</p>
          </Alert>
        )}
        {override && (
          <p className="text-[0.8rem] text-muted-foreground">
            {e.override.before} <code className="font-mono">--engine-override {override}</code>
            {e.override.after}
          </p>
        )}
      </SettingsGate>
    </>
  )
}

function EngineCard({
  engine,
  panel,
  expanded,
  onToggle,
  isDefault,
  defaultModel,
  onUse,
}: {
  engine: EngineOut
  panel: SettingsPanel
  expanded: boolean
  onToggle: () => void
  isDefault: boolean
  defaultModel: string | null
  onUse: (model: string) => Promise<boolean>
}) {
  const e = useT().settings.engines
  const health = useEngines((s) => s.health[engine.id]?.result ?? null)
  const checking = useEngines((s) => !!s.health[engine.id]?.checking)
  const list = useEngines((s) => s.models[engine.id])
  // The default engine's model, in the header so it shows with the card closed (none saved: the list's default).
  const shownModel = isDefault ? (defaultModel ?? list?.models.find((m) => m.default)?.id ?? null) : null
  const pill = health ? HEALTH_TEXT[health.status] : { label: e.notChecked, tone: 'text-faint bg-foreground/[0.04]' }
  const bodyId = `engine-${engine.id}`

  return (
    <div data-testid={`engine-card-${engine.id}`}>
      <button
        type="button"
        onClick={onToggle}
        aria-expanded={expanded}
        aria-controls={bodyId}
        className="flex w-full items-center gap-3 px-4 py-3 text-left outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring"
      >
        <div className="min-w-0 flex-1">
          <p className="flex min-w-0 items-center gap-2 text-[0.92rem]">
            <span className="shrink-0">{engine.display_name}</span>
            {isDefault && <span className="shrink-0 rounded-full bg-tint px-1.5 py-px text-[0.7rem] text-primary">{e.default}</span>}
            {shownModel && (
              <span className="truncate text-[0.8rem] text-muted-foreground" data-testid="engine-default-model">
                {modelName(list, shownModel)}
              </span>
            )}
          </p>
          <p className="text-[0.8rem] text-muted-foreground">{engineKind(engine)}</p>
        </div>
        <span className={cn('rounded-full px-2 py-0.5 text-[0.75rem]', pill.tone)} data-testid="engine-health">
          {checking ? e.checking : pill.label}
        </span>
        <ChevronDown className={cn('size-4 text-muted-foreground transition-transform duration-200', expanded && 'rotate-180')} />
      </button>
      <AnimatePresence initial={false}>
        {expanded && (
          <motion.div
            id={bodyId}
            initial={{ height: 0, opacity: 0 }}
            animate={{ height: 'auto', opacity: 1 }}
            exit={{ height: 0, opacity: 0 }}
            transition={{ duration: 0.22, ease: [0.22, 1, 0.36, 1] }}
            className="overflow-hidden"
          >
            <div className="space-y-4 px-4 pb-4">
              {engine.id === 'anthropic-api' && <ApiKeyField />}
              <EngineSetupActions engine={engine} panel={panel} />
              <ModelRow engine={engine} isDefault={isDefault} defaultModel={defaultModel} onUse={onUse} />
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  )
}

/** The model new books use with this engine, and "Use for new books" on the other engines. */
function ModelRow({
  engine,
  isDefault,
  defaultModel,
  onUse,
}: {
  engine: EngineOut
  isDefault: boolean
  defaultModel: string | null
  onUse: (model: string) => Promise<boolean>
}) {
  const e = useT().settings.engines
  const list = useEngines((s) => s.models[engine.id])
  const [loading, setLoading] = useState(!list)
  const [picked, setPicked] = useState<string | null>(null)
  const [typed, setTyped] = useState('')
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    let live = true
    void useEngines
      .getState()
      .loadModels(engine.id)
      .finally(() => live && setLoading(false))
    return () => {
      live = false
    }
  }, [engine.id])

  const models = list?.models ?? []
  const listDefault = models.find((m) => m.default)?.id ?? models[0]?.id ?? null
  const value = (isDefault ? defaultModel : picked) ?? picked ?? listDefault
  const id = `model-${engine.id}`

  const use = async (model: string) => {
    setSaving(true)
    const ok = await onUse(model)
    setSaving(false)
    if (ok) toast(getT().settings.engines.willUse(engine.display_name), { description: models.find((m) => m.id === model)?.display_name ?? model })
  }

  return (
    <div className="space-y-2">
      {list?.unavailable_reason && (
        <Alert tone="warn">
          <p>{list.unavailable_reason}</p>
        </Alert>
      )}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <label className="text-[0.88rem]" htmlFor={id}>
            {isDefault ? e.modelForNew : e.model}
          </label>
          {loading ? (
            <Loader2 className="size-4 animate-spin text-muted-foreground" aria-label={e.loadingModels} />
          ) : models.length > 0 ? (
            <Select
              value={value ?? undefined}
              onValueChange={(m) => {
                setPicked(m)
                if (isDefault) void use(m)
              }}
              disabled={saving}
            >
              <SelectTrigger id={id} className="min-w-48">
                <SelectValue placeholder={e.chooseModel} />
              </SelectTrigger>
              <SelectContent position="popper">
                {models.map((m) => (
                  <SelectItem key={m.id} value={m.id}>
                    {m.display_name}
                  </SelectItem>
                ))}
                {value && !models.some((m) => m.id === value) && <SelectItem value={value}>{value}</SelectItem>}
              </SelectContent>
            </Select>
          ) : (
            // No list (Ollama not running, or no models pulled): the model stays free text.
            <Input
              id={id}
              value={typed || (isDefault ? (defaultModel ?? '') : '')}
              onChange={(e) => setTyped(e.target.value)}
              onBlur={() => isDefault && typed.trim() && typed.trim() !== defaultModel && void use(typed.trim())}
              placeholder={e.modelName}
              className="h-8 w-48 font-mono text-[0.82rem]"
            />
          )}
        </div>
        {!isDefault && (
          <Button size="sm" variant="ghost" disabled={saving || !(value ?? typed.trim())} onClick={() => void use((value ?? typed.trim()) as string)}>
            {saving && <Loader2 className="animate-spin" />} {e.useForNew}
          </Button>
        )}
      </div>
    </div>
  )
}
