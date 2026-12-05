/**
 * E-readers: how EPUB exports of new books are prepared (`pipeline_defaults.output.ereader`,
 * E11). The Export screen can change it per book before exporting.
 */
import { useState } from 'react'
import { Switch } from '@/components/ui/switch'
import { schemaField } from '@/lib/pipelineDefaults'
import { FALLBACK_PRESET } from '@/stores/appSettings'
import { presetName } from '../labels'
import { Alert, Group, Lead, NumberField, ResetDefaults, Row, SettingsGate } from '../parts'
import { useSettingsPanel } from '../useSettingsPanel'

const BASE = 'output.ereader'
const PATHS = ['enabled', 'page_numbers', 'chars_per_page', 'normalize_cover', 'upgrade_epub2'].map((k) => `${BASE}.${k}`)

export function EreadersPanel() {
  const panel = useSettingsPanel()
  const [problem, setProblem] = useState<string | null>(null)
  const value = (key: string) => panel.effective(`${BASE}.${key}`)
  const error = (key: string) => panel.error(`pipeline_defaults.${BASE}.${key}`)
  const set = (key: string, v: unknown) => void panel.setDefault(`${BASE}.${key}`, v)
  const enabled = value('enabled') !== false
  const pages = value('page_numbers') !== 'off'
  return (
    <>
      <Lead>How EPUB exports of new books are prepared. You can change it for a book when you export it.</Lead>
      <SettingsGate panel={panel}>
        <Group>
          <Row
            label="Prepare EPUBs for Kindle and Kobo"
            htmlFor="er-enabled"
            hint="A cover that fills the screen, page numbers and the navigation e-readers look for. Reading apps open these books as usual."
            error={error('enabled')}
          >
            <Switch id="er-enabled" checked={enabled} onCheckedChange={(v) => set('enabled', v)} />
          </Row>
          <Row label="Add page numbers" htmlFor="er-pages" hint="So Kindle and Kobo show “page 12 of 340” instead of locations." error={error('page_numbers')}>
            <Switch id="er-pages" checked={pages} disabled={!enabled} onCheckedChange={(v) => set('page_numbers', v ? 'synthetic' : 'off')} />
          </Row>
          <Row label="Characters per page" hint="1,850 matches Kindle’s page numbers." htmlFor="er-cpp" error={problem ?? error('chars_per_page')}>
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
          <Row
            label="Fix covers e-readers cannot show"
            htmlFor="er-cover"
            hint="Re-encodes CMYK, progressive or very large cover images."
            error={error('normalize_cover')}
          >
            <Switch id="er-cover" checked={value('normalize_cover') !== false} disabled={!enabled} onCheckedChange={(v) => set('normalize_cover', v)} />
          </Row>
          <Row label="Upgrade EPUB 2 books" htmlFor="er-epub2" hint="Older books become EPUB 3, whose page list Kindle reads." error={error('upgrade_epub2')}>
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
