/**
 * Quality checks of new books (`pipeline_defaults.stages.analyze` and `.review`): read the book
 * first, run the free checks, and let the engine correct what they find. Until changed here, the
 * default approach (preset) decides.
 */
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Switch } from '@/components/ui/switch'
import { FALLBACK_PRESET } from '@/stores/appSettings'
import { presetName } from '../labels'
import { Alert, Group, Lead, ResetDefaults, Row, SettingsGate } from '../parts'
import { useSettingsPanel } from '../useSettingsPanel'

type Scope = 'findings' | 'all'
const PATHS = ['stages.analyze.enabled', 'stages.review.enabled', 'stages.review.llm_pass', 'stages.review.llm_scope']

export function QualityPanel() {
  const panel = useSettingsPanel()
  const flag = (path: string) => panel.effective(path) === true
  const error = (path: string) => panel.error(`pipeline_defaults.${path}`)
  const review = flag('stages.review.enabled')
  const llm = flag('stages.review.llm_pass')
  return (
    <>
      <Lead>How new books are checked. Each book can change this in its own settings.</Lead>
      <SettingsGate panel={panel}>
        <Group>
          <Row
            label="Read the book first"
            htmlFor="q-analyze"
            hint="Finds names and key terms for the glossary and notes the style before translating."
            error={error('stages.analyze.enabled')}
          >
            <Switch id="q-analyze" checked={flag('stages.analyze.enabled')} onCheckedChange={(v) => void panel.setDefault('stages.analyze.enabled', v)} />
          </Row>
          <Row
            label="Check each translation"
            htmlFor="q-checks"
            hint="Free checks: missing text, untranslated passages, wrong language, broken formatting."
            error={error('stages.review.enabled')}
          >
            <Switch id="q-checks" checked={review} onCheckedChange={(v) => void panel.setDefault('stages.review.enabled', v)} />
          </Row>
          <Row
            label="Let the engine fix what the checks find"
            htmlFor="q-llm"
            hint={review ? 'Sends flagged paragraphs back for a second pass. Uses more of your plan.' : 'Needs “Check each translation”.'}
            error={error('stages.review.llm_pass')}
          >
            <Switch id="q-llm" checked={llm} disabled={!review} onCheckedChange={(v) => void panel.setDefault('stages.review.llm_pass', v)} />
          </Row>
          <Row label="Second pass covers" htmlFor="q-scope" error={error('stages.review.llm_scope')}>
            <Select
              value={(panel.effective('stages.review.llm_scope') as Scope | undefined) ?? 'findings'}
              onValueChange={(v) => void panel.setDefault('stages.review.llm_scope', v)}
              disabled={!review || !llm}
            >
              <SelectTrigger id="q-scope" className="min-w-44">
                <SelectValue />
              </SelectTrigger>
              <SelectContent position="popper">
                <SelectItem value="findings">Flagged paragraphs</SelectItem>
                <SelectItem value="all">Every paragraph</SelectItem>
              </SelectContent>
            </Select>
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
