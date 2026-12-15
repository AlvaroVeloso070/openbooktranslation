/**
 * Which model does each part of the work, for books added from now on: the translation (the
 * default engine and model, `default_engine`/`default_model`, chosen with the same select as a
 * book's and saved at once), the analysis and the review (`pipeline_defaults.stages.analyze.engine`
 * and `.review.engine`, "Same as translation" until another model is chosen). A stage turned off in
 * Quality shows its row disabled, with a link there. Existing books keep their own settings.
 * Engines are set up in Engines (a link under the rows goes there).
 */
import { Settings2 } from 'lucide-react'
import { useEffect, useState } from 'react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { EngineModelSelect } from '@/features/translate/EngineModelSelect'
import { StageEngineSelect, type StageEngineValue } from '@/features/translate/StageEngineSelect'
import { getT, useT } from '@/i18n'
import { FALLBACK_PRESET } from '@/stores/appSettings'
import { modelName, useEngines } from '@/stores/engines'
import { useUi } from '@/stores/ui'
import { presetName } from '../labels'
import { Alert, Group, Lead, ResetDefaults, Row, SettingsGate } from '../parts'
import { useSettingsPanel, type SettingsPanel } from '../useSettingsPanel'
import { useTranslationDefault } from '../useTranslationDefault'

const ANALYZE = 'stages.analyze.engine'
const REVIEW = 'stages.review.engine'
const PATHS = [ANALYZE, REVIEW]

export function ModelsPanel() {
  const t = useT().settings.models
  const panel = useSettingsPanel()
  return (
    <>
      <Lead>{t.lead}</Lead>
      <SettingsGate panel={panel}>
        <ModelsForm panel={panel} />
      </SettingsGate>
    </>
  )
}

function ModelsForm({ panel }: { panel: SettingsPanel }) {
  const t = useT().settings.models
  const flag = (path: string) => panel.effective(path) === true
  const review = flag('stages.review.enabled') && flag('stages.review.llm_pass')

  useEffect(() => {
    void useEngines.getState().loadAll()
  }, [])

  return (
    <>
      <Group>
        <TranslationRow panel={panel} />
        <StageRow
          panel={panel}
          path={ANALYZE}
          label={t.analysis}
          hint={t.analysisHint}
          modelLabel={t.analysisModel}
          on={flag('stages.analyze.enabled')}
          off={t.analysisOff}
        />
        <StageRow panel={panel} path={REVIEW} label={t.review} hint={t.reviewHint} modelLabel={t.reviewModel} on={review} off={t.reviewOff} />
      </Group>
      <Button
        size="sm"
        variant="link"
        className="h-auto px-0 text-[0.83rem]"
        onClick={() => useUi.getState().set({ settingsSection: 'engines', settingsEngine: null })}
      >
        <Settings2 /> {t.setUpEngines}
      </Button>
      {panel.formError && (
        <Alert>
          <p>{panel.formError}</p>
        </Alert>
      )}
      <ResetDefaults panel={panel} paths={PATHS} presetLabel={presetName(panel.settings?.default_preset ?? FALLBACK_PRESET)} />
    </>
  )
}

/** `default_engine` and `default_model`: saved as soon as a model is picked, with a toast. */
function TranslationRow({ panel }: { panel: SettingsPanel }) {
  const t = useT().settings.models
  const current = useTranslationDefault(panel)
  const engines = useEngines((s) => s.engines)
  const [saving, setSaving] = useState(false)

  const choose = async (engine: string, picked: string) => {
    if (engine === current.id && picked === current.model) return
    setSaving(true)
    const ok = await panel.save({ default_engine: engine, default_model: picked }, ['default_engine', 'default_model'])
    setSaving(false)
    if (!ok) return
    const name = engines.find((e) => e.id === engine)?.display_name ?? engine
    toast(getT().settings.engines.willUse(name), { description: modelName(useEngines.getState().models[engine], picked) })
  }

  return (
    <Row label={t.translation} id="models-translation-label" hint={t.translationHint} error={panel.error('default_engine') ?? panel.error('default_model')}>
      <EngineModelSelect
        id="models-translation"
        label={t.translationModel}
        engine={current.id}
        model={current.model}
        disabled={saving}
        onChange={(e, m) => void choose(e, m)}
      />
    </Row>
  )
}

/** One of the stages that can have an engine of its own, saved whole (`{id, model}`) or left out. */
function StageRow({
  panel,
  path,
  label,
  hint,
  modelLabel,
  on,
  off,
}: {
  panel: SettingsPanel
  path: string
  label: string
  hint: string
  modelLabel: string
  on: boolean
  off: string
}) {
  const t = useT().settings.models
  const translation = useTranslationDefault(panel)
  const stored = panel.effective(path)
  const value = stored && typeof stored === 'object' ? (stored as StageEngineValue) : null
  const full = `pipeline_defaults.${path}`
  const error = panel.error(full) ?? panel.error(`${full}.id`) ?? panel.error(`${full}.model`)
  return (
    <Row
      label={label}
      hint={
        on ? (
          hint
        ) : (
          <>
            {off}{' '}
            <Button type="button" variant="link" className="h-auto p-0 text-[0.8rem]" onClick={() => useUi.getState().set({ settingsSection: 'quality' })}>
              {t.turnOnInQuality}
            </Button>
          </>
        )
      }
      error={error}
    >
      <StageEngineSelect
        id={`models-${path.split('.')[1]}`}
        label={modelLabel}
        value={value}
        fallback={{ engine: translation.id, model: translation.model }}
        disabled={!on}
        onChange={(next) => void (next ? panel.setDefault(path, next) : panel.resetDefaults([path]))}
      />
    </Row>
  )
}
