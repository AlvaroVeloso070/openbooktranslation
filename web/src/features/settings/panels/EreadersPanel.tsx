/**
 * E-readers: how EPUB exports of new books are prepared (`pipeline_defaults.output.ereader`,
 * E11). The Export screen can change it per book before exporting.
 */
import { useState } from 'react'
import { Switch } from '@/components/ui/switch'
import { useT } from '@/i18n'
import { schemaField } from '@/lib/pipelineDefaults'
import { FALLBACK_PRESET } from '@/stores/appSettings'
import { presetName } from '../labels'
import { Alert, Group, Lead, NumberField, ResetDefaults, Row, SettingsGate } from '../parts'
import { useSettingsPanel } from '../useSettingsPanel'

const BASE = 'output.ereader'
const PATHS = ['enabled', 'page_numbers', 'chars_per_page', 'normalize_cover', 'upgrade_epub2'].map((k) => `${BASE}.${k}`)

export function EreadersPanel() {
  const r = useT().settings.ereaders
  const panel = useSettingsPanel()
  const [problem, setProblem] = useState<string | null>(null)
  const value = (key: string) => panel.effective(`${BASE}.${key}`)
  const error = (key: string) => panel.error(`pipeline_defaults.${BASE}.${key}`)
  const set = (key: string, v: unknown) => void panel.setDefault(`${BASE}.${key}`, v)
  const enabled = value('enabled') !== false
  const pages = value('page_numbers') !== 'off'
  return (
    <>
      <Lead>{r.lead}</Lead>
      <SettingsGate panel={panel}>
        <Group>
          <Row label={r.prepare} htmlFor="er-enabled" hint={r.prepareHint} error={error('enabled')}>
            <Switch id="er-enabled" checked={enabled} onCheckedChange={(v) => set('enabled', v)} />
          </Row>
          <Row label={r.pages} htmlFor="er-pages" hint={r.pagesHint} error={error('page_numbers')}>
            <Switch id="er-pages" checked={pages} disabled={!enabled} onCheckedChange={(v) => set('page_numbers', v ? 'synthetic' : 'off')} />
          </Row>
          <Row label={r.cpp} hint={r.cppHint} htmlFor="er-cpp" error={problem ?? error('chars_per_page')}>
            <NumberField
              id="er-cpp"
              value={Number(value('chars_per_page') ?? 1850)}
              field={schemaField(panel.schema, `${BASE}.chars_per_page`)}
              fallback={{ min: 500, max: 10_000 }}
              step={50}
              disabled={!enabled || !pages}
              onProblem={setProblem}
              onCommit={(v) => set('chars_per_page', v)}
            />
          </Row>
          <Row label={r.cover} htmlFor="er-cover" hint={r.coverHint} error={error('normalize_cover')}>
            <Switch id="er-cover" checked={value('normalize_cover') !== false} disabled={!enabled} onCheckedChange={(v) => set('normalize_cover', v)} />
          </Row>
          <Row label={r.epub2} htmlFor="er-epub2" hint={r.epub2Hint} error={error('upgrade_epub2')}>
            <Switch id="er-epub2" checked={value('upgrade_epub2') !== false} disabled={!enabled} onCheckedChange={(v) => set('upgrade_epub2', v)} />
          </Row>
        </Group>
        {panel.formError && (
          <Alert>
            <p>{panel.formError}</p>
          </Alert>
        )}
        <ResetDefaults panel={panel} paths={PATHS} presetLabel={presetName(panel.settings?.default_preset ?? FALLBACK_PRESET)} />
      </SettingsGate>
    </>
  )
}
