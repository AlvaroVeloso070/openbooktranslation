/**
 * Translation defaults for books added from now on: first, in a block of its own, the engine and
 * model (`default_engine`/`default_model`, chosen with the same select as a book's, saved at once);
 * then target language and approach (`default_*`), effort, parallel requests, style instructions
 * and chunking (`pipeline_defaults`). Existing books keep their own settings. Engines are set up in
 * Engines (a link under the select goes there).
 *
 * The style instructions are saved when the field loses focus; emptied, they leave
 * `pipeline_defaults` (the approach's, empty, apply). "Use the approach's values" leaves them
 * alone: they are not part of an approach.
 */
import { Cpu, Settings2 } from 'lucide-react'
import { useEffect, useState } from 'react'
import { toast } from 'sonner'
import { LanguageSelect } from '@/components/LanguageSelect'
import { Segmented } from '@/components/Segmented'
import { Button } from '@/components/ui/button'
import { Slider } from '@/components/ui/slider'
import { Textarea } from '@/components/ui/textarea'
import { EngineModelSelect } from '@/features/translate/EngineModelSelect'
import { getT, useT } from '@/i18n'
import { defaultTargetLanguage, languageName } from '@/lib/languages'
import { schemaField } from '@/lib/pipelineDefaults'
import { defaultEngine, FALLBACK_PRESET, useAppSettings } from '@/stores/appSettings'
import { modelName, useEngines } from '@/stores/engines'
import { useUi } from '@/stores/ui'
import { presetName } from '../labels'
import { Alert, Group, Lead, NumberField, ResetDefaults, Row, SettingsGate } from '../parts'
import { useSettingsPanel, type SettingsPanel } from '../useSettingsPanel'

type Effort = 'low' | 'medium' | 'high'
const PIPELINE_PATHS = ['engine.effort', 'engine.concurrency', 'stages.translate.chunk_tokens', 'stages.translate.context.previous_blocks']
const STYLE = 'stages.translate.style_prompt'

export function TranslationPanel() {
  const t = useT()
  const panel = useSettingsPanel()
  return (
    <>
      <Lead>{t.settings.translation.lead}</Lead>
      <SettingsGate panel={panel}>
        <TranslationForm panel={panel} />
      </SettingsGate>
    </>
  )
}

function TranslationForm({ panel }: { panel: SettingsPanel }) {
  const tr = useT().settings.translation
  const settings = panel.settings!
  const presets = useAppSettings((s) => s.presets)
  const preset = settings.default_preset ?? FALLBACK_PRESET
  const presetNames = presets.length > 0 ? presets.map((p) => p.name) : ['fast', 'quality']
  const concurrencyField = schemaField(panel.schema, 'engine.concurrency')
  const maxConcurrency = concurrencyField?.maximum ?? 16
  const effectiveConcurrency = Number(panel.effective('engine.concurrency') ?? 1)
  const [concurrency, setConcurrency] = useState<number | null>(null)
  const [problems, setProblems] = useState<Record<string, string | null>>({})

  const problem = (path: string) => problems[path] ?? panel.error(`pipeline_defaults.${path}`)

  return (
    <>
      <DefaultEngineGroup panel={panel} />
      <Group>
        <Row
          label={tr.target}
          htmlFor="def-target"
          hint={settings.default_target_language ? undefined : tr.targetUnset(languageName(defaultTargetLanguage()))}
          error={panel.error('default_target_language')}
        >
          <LanguageSelect
            id="def-target"
            value={settings.default_target_language ?? defaultTargetLanguage()}
            onChange={(tag) => void panel.save({ default_target_language: tag }, ['default_target_language'])}
          />
        </Row>
        <Row label={tr.approach} id="def-preset-label" hint={tr.approachHint} error={panel.error('default_preset')}>
          <Segmented
            aria-label={tr.approach}
            value={preset}
            onValueChange={(v) => void panel.save({ default_preset: v }, ['default_preset'])}
            items={presetNames.map((name) => ({ value: name, label: presetName(name) }))}
          />
        </Row>
        <Row label={tr.effort} hint={tr.effortHint} error={problem('engine.effort')}>
          <Segmented<Effort>
            aria-label={tr.effort}
            value={(panel.effective('engine.effort') as Effort | undefined) ?? 'medium'}
            onValueChange={(v) => void panel.setDefault('engine.effort', v)}
            items={[
              { value: 'low', label: tr.efforts.low },
              { value: 'medium', label: tr.efforts.medium },
              { value: 'high', label: tr.efforts.high },
            ]}
          />
        </Row>
        <Row label={tr.concurrency} id="def-concurrency-label" hint={tr.concurrencyHint} error={problem('engine.concurrency')}>
          <div className="flex w-48 items-center gap-3">
            <Slider
              aria-labelledby="def-concurrency-label"
              min={concurrencyField?.minimum ?? 1}
              max={maxConcurrency}
              step={1}
              value={[concurrency ?? effectiveConcurrency]}
              onValueChange={([v]) => setConcurrency(v)}
              onValueCommit={([v]) => {
                void panel.setDefault('engine.concurrency', v).finally(() => setConcurrency(null))
              }}
            />
            <span className="w-5 text-right text-[0.88rem] tabular">{concurrency ?? effectiveConcurrency}</span>
          </div>
        </Row>
      </Group>
      <StyleGroup panel={panel} />
      <Group title={tr.chunks} description={tr.chunksDescription}>
        <Row label={tr.chunkSize} hint={tr.chunkSizeHint} htmlFor="def-chunk" error={problem('stages.translate.chunk_tokens')}>
          <div className="flex items-center gap-2">
            <NumberField
              id="def-chunk"
              value={Number(panel.effective('stages.translate.chunk_tokens') ?? 2000)}
              field={schemaField(panel.schema, 'stages.translate.chunk_tokens')}
              fallback={{ min: 1, max: 200_000 }}
              step={100}
              onProblem={(p) => setProblems((x) => ({ ...x, 'stages.translate.chunk_tokens': p }))}
              onCommit={(v) => void panel.setDefault('stages.translate.chunk_tokens', v)}
            />
            <span className="text-[0.82rem] text-muted-foreground">{tr.tokens}</span>
          </div>
        </Row>
        <Row label={tr.context} hint={tr.contextHint} htmlFor="def-context" error={problem('stages.translate.context.previous_blocks')}>
          <div className="flex items-center gap-2">
            <NumberField
              id="def-context"
              value={Number(panel.effective('stages.translate.context.previous_blocks') ?? 3)}
              field={schemaField(panel.schema, 'stages.translate.context.previous_blocks')}
              fallback={{ min: 0, max: 50 }}
              className="w-20"
              onProblem={(p) => setProblems((x) => ({ ...x, 'stages.translate.context.previous_blocks': p }))}
              onCommit={(v) => void panel.setDefault('stages.translate.context.previous_blocks', v)}
            />
            <span className="text-[0.82rem] text-muted-foreground">{tr.paragraphs}</span>
          </div>
        </Row>
      </Group>
      {panel.formError && (
        <Alert>
          <p>{panel.formError}</p>
        </Alert>
      )}
      <ResetDefaults panel={panel} paths={PIPELINE_PATHS} presetLabel={presetName(preset)} />
    </>
  )
}

/**
 * The engine and model new books use, first in the panel and set apart: the same select as a
 * book's (only engines that are set up), saved as soon as a model is picked, with a toast.
 */
function DefaultEngineGroup({ panel }: { panel: SettingsPanel }) {
  const tr = useT().settings.translation
  const presets = useAppSettings((s) => s.presets)
  const current = defaultEngine({ settings: panel.settings, presets })
  const list = useEngines((s) => s.models[current.id])
  const engines = useEngines((s) => s.engines)
  const [saving, setSaving] = useState(false)
  // No model saved with the engine: the engine's own default.
  const model = current.model ?? list?.models.find((m) => m.default)?.id ?? ''

  useEffect(() => {
    void useEngines.getState().loadAll()
  }, [])

  const choose = async (engine: string, picked: string) => {
    if (engine === current.id && picked === current.model) return
    setSaving(true)
    const ok = await panel.save({ default_engine: engine, default_model: picked }, ['default_engine', 'default_model'])
    setSaving(false)
    if (!ok) return
    const name = engines.find((e) => e.id === engine)?.display_name ?? engine
    toast(getT().settings.engines.willUse(name), { description: modelName(useEngines.getState().models[engine], picked) })
  }

  const error = panel.error('default_engine') ?? panel.error('default_model')
  return (
    <section aria-labelledby="def-engine-title" className="rounded-xl border border-primary/30 bg-tint px-4 py-4">
      <div className="flex items-start gap-3">
        <span className="mt-0.5 grid size-7 shrink-0 place-items-center rounded-md bg-primary text-primary-foreground">
          <Cpu className="size-3.5" />
        </span>
        <div className="min-w-0 flex-1 space-y-3">
          <div>
            <h3 id="def-engine-title" className="text-[0.95rem] font-semibold">
              {tr.defaultEngine}
            </h3>
            <p className="mt-0.5 text-[0.83rem] leading-relaxed text-muted-foreground">{tr.defaultEngineHint}</p>
          </div>
          <EngineModelSelect
            id="def-engine"
            engine={current.id}
            model={model}
            onChange={(engine, picked) => void choose(engine, picked)}
            disabled={saving}
            className="w-full max-w-md bg-background"
          />
          {error && (
            <p className="text-[0.8rem] leading-relaxed text-destructive" role="alert">
              {error}
            </p>
          )}
          <Button
            size="sm"
            variant="link"
            className="h-auto px-0 text-[0.83rem]"
            onClick={() => useUi.getState().set({ settingsSection: 'engines', settingsEngine: null })}
          >
            <Settings2 /> {tr.setUpEngines}
          </Button>
        </div>
      </div>
    </section>
  )
}

/** The style instructions new books get (`pipeline_defaults.stages.translate.style_prompt`). */
function StyleGroup({ panel }: { panel: SettingsPanel }) {
  const tr = useT().settings.translation
  const stored = String(panel.effective(STYLE) ?? '')
  const [draft, setDraft] = useState<string | null>(null)
  const error = panel.error(`pipeline_defaults.${STYLE}`)

  const commit = () => {
    if (draft === null) return
    const value = draft.trim()
    if (value === stored.trim()) return setDraft(null)
    const saved = value ? panel.setDefault(STYLE, value) : panel.resetDefaults([STYLE])
    // The draft stays on screen until the store has the new value (or with the error).
    void saved.then((ok) => ok && setDraft(null))
  }

  return (
    <Group title={tr.style} description={tr.styleDescription}>
      <div className="space-y-2 px-4 py-3">
        <label htmlFor="def-style" className="text-[0.92rem]">
          {tr.styleLabel}
        </label>
        <Textarea
          id="def-style"
          rows={3}
          maxLength={10000}
          value={draft ?? stored}
          placeholder={tr.stylePlaceholder}
          aria-invalid={error ? true : undefined}
          onChange={(e) => setDraft(e.target.value)}
          onBlur={commit}
        />
        {error && (
          <p className="text-[0.8rem] leading-relaxed text-destructive" role="alert">
            {error}
          </p>
        )}
      </div>
    </Group>
  )
}
