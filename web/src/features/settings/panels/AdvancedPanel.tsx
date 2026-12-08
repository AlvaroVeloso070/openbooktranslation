/**
 * Advanced: where the library lives and where the server listens (read-only: they are set when
 * the server starts, with where each value came from), where `obt launch` opens the app (its own
 * window or a browser tab, ADR 0018), how much the log records and the largest book an import
 * accepts. A change that needs a new server offers "Restart now" (ADR 0019).
 */
import { Copy, Loader2, RotateCw } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'
import { Segmented } from '@/components/Segmented'
import { Button } from '@/components/ui/button'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { restartApp, useAddons } from '@/features/system/addons'
import { isTranslating } from '@/features/system/quit'
import { getT, useT } from '@/i18n'
import { useLibrary } from '@/stores/library'
import { SOURCE_TEXT } from '../labels'
import { Alert, Cmd, Group, Lead, NumberField, Row, SettingsGate } from '../parts'
import { useSettingsPanel } from '../useSettingsPanel'
import type { LogLevel, SettingSource, WindowMode } from '../settingsApi'

const LOG_LEVELS = ['ERROR', 'WARNING', 'INFO', 'DEBUG'] as const satisfies readonly LogLevel[]
const WINDOW_MODES = ['app', 'browser'] as const satisfies readonly WindowMode[]

/** The change applies after a restart: a button when this app can restart itself, else a sentence. */
function RestartNotice() {
  const r = useT().settings.advanced.restart
  const { addons } = useAddons()
  const translating = useLibrary(isTranslating)
  const [restarting, setRestarting] = useState(false)
  const restart = async () => {
    setRestarting(true)
    if (!(await restartApp())) setRestarting(false)
  }
  return (
    <Alert tone="warn">
      <p>{addons?.can_restart === false ? r.byHand : translating ? `${r.needed} ${r.translating}` : r.needed}</p>
      {addons?.can_restart && (
        <Button size="sm" className="mt-2" onClick={() => void restart()} disabled={restarting || translating}>
          {restarting ? <Loader2 className="animate-spin" /> : <RotateCw />} {r.now}
        </Button>
      )}
    </Alert>
  )
}

function Source({ source, flag, env }: { source: SettingSource; flag: string; env: string }) {
  const t = useT()
  const how = source === 'flag' ? `${SOURCE_TEXT.flag} (${flag})` : source === 'env' ? `${SOURCE_TEXT.env} (${env})` : SOURCE_TEXT[source]
  return <span data-testid="setting-source">{t.settings.advanced.setWhenStarts(how)}</span>
}

export function AdvancedPanel() {
  const a = useT().settings.advanced
  const panel = useSettingsPanel()
  const [problem, setProblem] = useState<string | null>(null)
  const s = panel.settings
  const overridden = (name: string) => s?.overridden.includes(name)

  const copy = async (text: string) => {
    try {
      await navigator.clipboard.writeText(text)
      toast(getT().settings.advanced.copied)
    } catch {
      toast.error(getT().settings.advanced.copyFailed)
    }
  }

  return (
    <>
      <Lead>{a.lead}</Lead>
      <SettingsGate panel={panel}>
        {s && (
          <>
            <Group>
              <Row
                label={a.libraryFolder}
                hint={
                  <>
                    <span className="block select-all break-all font-mono text-foreground/80" data-testid="data-dir">
                      {s.data_dir.value}
                    </span>
                    <Source source={s.data_dir.source} flag="--data-dir" env="OBT_DATA_DIR" />
                  </>
                }
              >
                <Button size="sm" variant="outline" onClick={() => void copy(s.data_dir.value)}>
                  <Copy /> {a.copyPath}
                </Button>
              </Row>
              <Row
                label={a.address}
                hint={
                  <>
                    <span className="font-mono text-foreground/80" data-testid="address">
                      {s.host.value}:{s.port.value === 0 ? a.anyPort : s.port.value}
                    </span>{' '}
                    {s.host.value === '127.0.0.1' || s.host.value === 'localhost' || s.host.value === '::1' ? a.localOnly : a.networkOpen}
                    <br />
                    <Source source={s.host.source} flag="--host" env="OBT_HOST" />{' '}
                    {s.port.source !== s.host.source && <>{a.port(SOURCE_TEXT[s.port.source])}</>}
                  </>
                }
              >
                <span />
              </Row>
            </Group>
            <Group>
              <Row label={a.openIn} hint={a.openInHint} error={panel.error('window')}>
                <Segmented
                  aria-label={a.openIn}
                  value={s.window}
                  onValueChange={(v) => void panel.save({ window: v }, ['window'])}
                  items={WINDOW_MODES.map((v) => ({ value: v, label: a.openIns[v] }))}
                />
              </Row>
              <Row
                label={a.logDetail}
                htmlFor="adv-log"
                hint={
                  overridden('log_level') ? (
                    <>
                      <Cmd>OBT_LOG_LEVEL</Cmd> {a.logEnvOverride}
                    </>
                  ) : (
                    a.logHint
                  )
                }
                error={panel.error('log_level')}
              >
                <Select value={s.log_level} onValueChange={(v) => void panel.save({ log_level: v as LogLevel }, ['log_level'])}>
                  <SelectTrigger id="adv-log" className="min-w-32">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent position="popper">
                    {LOG_LEVELS.map((l) => (
                      <SelectItem key={l} value={l}>
                        {a.logLevels[l]}
                      </SelectItem>
                    ))}
                    {!LOG_LEVELS.some((l) => l === s.log_level) && <SelectItem value={s.log_level}>{s.log_level}</SelectItem>}
                  </SelectContent>
                </Select>
              </Row>
              <Row label={a.maxUpload} htmlFor="adv-upload" hint={a.maxUploadHint} error={problem ?? panel.error('max_upload_mb')}>
                <div className="flex items-center gap-2">
                  <NumberField
                    id="adv-upload"
                    value={s.max_upload_mb}
                    field={null}
                    fallback={{ min: 1, max: 100_000 }}
                    onProblem={setProblem}
                    onCommit={(v) => void panel.save({ max_upload_mb: v }, ['max_upload_mb'])}
                  />
                  <span className="text-[0.82rem] text-muted-foreground">MB</span>
                </div>
              </Row>
            </Group>
            {s.restart_required && <RestartNotice />}
            {panel.formError && (
              <Alert>
                <p>{panel.formError}</p>
              </Alert>
            )}
          </>
        )}
      </SettingsGate>
    </>
  )
}
