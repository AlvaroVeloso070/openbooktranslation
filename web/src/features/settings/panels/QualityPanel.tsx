/**
 * Quality checks of new books (`pipeline_defaults.stages.analyze` and `.review`): read the book
 * first, run the free checks, and let the engine correct what they find; then the meaning checks
 * with an embedding model (`EmbeddingsGroup`, E17). Until changed here, the default approach
 * (preset) decides.
 */
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Switch } from '@/components/ui/switch'
import { useT } from '@/i18n'
import { FALLBACK_PRESET } from '@/stores/appSettings'
import { presetName } from '../labels'
import { Alert, Group, Lead, ResetDefaults, Row, SettingsGate } from '../parts'
import { useSettingsPanel } from '../useSettingsPanel'
import { EMBEDDING_PATHS } from '../useEmbeddings'
import { EmbeddingsGroup } from './EmbeddingsGroup'

type Scope = 'auto' | 'findings' | 'all'
const PATHS = ['stages.analyze.enabled', 'stages.review.enabled', 'stages.review.llm_pass', 'stages.review.llm_scope', ...EMBEDDING_PATHS]

export function QualityPanel() {
  const q = useT().settings.quality
  const panel = useSettingsPanel()
  const flag = (path: string) => panel.effective(path) === true
  const error = (path: string) => panel.error(`pipeline_defaults.${path}`)
  const review = flag('stages.review.enabled')
  const llm = flag('stages.review.llm_pass')
  return (
    <>
      <Lead>{q.lead}</Lead>
      <SettingsGate panel={panel}>
        <Group>
          <Row label={q.analyze} htmlFor="q-analyze" hint={q.analyzeHint} error={error('stages.analyze.enabled')}>
            <Switch id="q-analyze" checked={flag('stages.analyze.enabled')} onCheckedChange={(v) => void panel.setDefault('stages.analyze.enabled', v)} />
          </Row>
          <Row label={q.checks} htmlFor="q-checks" hint={q.checksHint} error={error('stages.review.enabled')}>
            <Switch id="q-checks" checked={review} onCheckedChange={(v) => void panel.setDefault('stages.review.enabled', v)} />
          </Row>
          <Row label={q.llm} htmlFor="q-llm" hint={review ? q.llmHint : q.llmNeeds} error={error('stages.review.llm_pass')}>
            <Switch id="q-llm" checked={llm} disabled={!review} onCheckedChange={(v) => void panel.setDefault('stages.review.llm_pass', v)} />
          </Row>
          <Row label={q.scope} htmlFor="q-scope" error={error('stages.review.llm_scope')}>
            <Select
              value={(panel.effective('stages.review.llm_scope') as Scope | undefined) ?? 'auto'}
              onValueChange={(v) => void panel.setDefault('stages.review.llm_scope', v)}
              disabled={!review || !llm}
            >
              <SelectTrigger id="q-scope" className="min-w-44">
                <SelectValue />
              </SelectTrigger>
              <SelectContent position="popper">
                <SelectItem value="auto">{q.scopes.auto}</SelectItem>
                <SelectItem value="findings">{q.scopes.findings}</SelectItem>
                <SelectItem value="all">{q.scopes.all}</SelectItem>
              </SelectContent>
            </Select>
          </Row>
        </Group>
        <EmbeddingsGroup panel={panel} />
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
