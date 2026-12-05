/**
 * Translation defaults for books added from now on: target language and approach (`default_*`),
 * effort, parallel requests and chunking (`pipeline_defaults`). Existing books keep their own
 * settings. The engine and model are chosen in Engines.
 */
import { useEffect, useState } from 'react'
import { LanguageSelect } from '@/components/LanguageSelect'
import { Segmented } from '@/components/Segmented'
import { Button } from '@/components/ui/button'
import { Slider } from '@/components/ui/slider'
import { defaultTargetLanguage, languageName } from '@/lib/languages'
import { schemaField } from '@/lib/pipelineDefaults'
import { defaultEngine, FALLBACK_PRESET, useAppSettings } from '@/stores/appSettings'
import { modelName, useEngineStatus } from '@/stores/engineStatus'
import { useUi } from '@/stores/ui'
import { presetName } from '../labels'
import { Alert, Group, Lead, NumberField, ResetDefaults, Row, SettingsGate } from '../parts'
import { useSettingsPanel, type SettingsPanel } from '../useSettingsPanel'

type Effort = 'low' | 'medium' | 'high'
const PIPELINE_PATHS = ['engine.effort', 'engine.concurrency', 'stages.translate.chunk_tokens', 'stages.translate.context.previous_blocks']

export function TranslationPanel() {
  const panel = useSettingsPanel()
  return (
    <>
      <Lead>Defaults for books you add from now on. Each book can change them in its own settings.</Lead>
      <SettingsGate panel={panel}>
        <TranslationForm panel={panel} />
      </SettingsGate>
    </>
  )
}

function TranslationForm({ panel }: { panel: SettingsPanel }) {
  const settings = panel.settings!
  const presets = useAppSettings((s) => s.presets)
  const engines = useEngineStatus((s) => s.engines)
  const current = defaultEngine({ settings, presets })
  const models = useEngineStatus((s) => s.models[current.id])
  const preset = settings.default_preset ?? FALLBACK_PRESET
  const presetNames = presets.length > 0 ? presets.map((p) => p.name) : ['fast', 'quality']
  const concurrencyField = schemaField(panel.schema, 'engine.concurrency')
  const maxConcurrency = concurrencyField?.maximum ?? 16
  const effectiveConcurrency = Number(panel.effective('engine.concurrency') ?? 1)
  const [concurrency, setConcurrency] = useState<number | null>(null)
  const [problems, setProblems] = useState<Record<string, string | null>>({})

  useEffect(() => {
    void useEngineStatus.getState().load()
    void useEngineStatus.getState().loadModels(current.id)
  }, [current.id])

  const engineName = engines.find((e) => e.id === current.id)?.display_name ?? current.id
  const problem = (path: string) => problems[path] ?? panel.error(`pipeline_defaults.${path}`)

  return (
    <>
      <Group>
        <Row
          label="Translate into"
          htmlFor="def-target"
          hint={settings.default_target_language ? undefined : `Not set yet: books added without a language go to ${languageName(defaultTargetLanguage())}.`}
          error={panel.error('default_target_language')}
        >
          <LanguageSelect
            id="def-target"
            value={settings.default_target_language ?? defaultTargetLanguage()}
            onChange={(tag) => void panel.save({ default_target_language: tag }, ['default_target_language'])}
          />
        </Row>
        <Row
          label="Approach"
          id="def-preset-label"
          hint="Careful reads the book first and checks every chapter. Quick goes straight through."
          error={panel.error('default_preset')}
        >
          <Segmented
            aria-label="Approach"
            value={preset}
            onValueChange={(v) => void panel.save({ default_preset: v }, ['default_preset'])}
            items={presetNames.map((name) => ({ value: name, label: presetName(name) }))}
          />
        </Row>
        <Row label="Engine and model" hint={[engineName, modelName(models, current.model)].filter(Boolean).join(' · ')}>
          <Button size="sm" variant="outline" onClick={() => useUi.getState().set({ settingsSection: 'engines', settingsEngine: current.id })}>
            Change…
          </Button>
        </Row>
        <Row label="Effort" hint="How long the model thinks before translating. Higher is slower and more careful." error={problem('engine.effort')}>
          <Segmented<Effort>
            aria-label="Effort"
            value={(panel.effective('engine.effort') as Effort | undefined) ?? 'medium'}
            onValueChange={(v) => void panel.setDefault('engine.effort', v)}
            items={[
              { value: 'low', label: 'Low' },
              { value: 'medium', label: 'Medium' },
              { value: 'high', label: 'High' },
            ]}
          />
        </Row>
        <Row label="Parallel requests" id="def-concurrency-label" hint="More is faster but reaches rate limits sooner." error={problem('engine.concurrency')}>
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
      <Group title="Chunks" description="How the book is cut into requests. The defaults suit most books.">
        <Row label="Chunk size" hint="Tokens of source text per request." htmlFor="def-chunk" error={problem('stages.translate.chunk_tokens')}>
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
            <span className="text-[0.82rem] text-muted-foreground">tokens</span>
          </div>
        </Row>
        <Row
          label="Context"
          hint="Earlier paragraphs sent along so the tone carries over."
          htmlFor="def-context"
          error={problem('stages.translate.context.previous_blocks')}
        >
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
            <span className="text-[0.82rem] text-muted-foreground">paragraphs</span>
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
