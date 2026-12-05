/**
 * Advanced: where the library lives and where the server listens (read-only: they are set when
 * the server starts, with where each value came from), how much the log records and the largest
 * book an import accepts.
 */
import { Copy } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { SOURCE_TEXT } from '../labels'
import { Alert, Cmd, Group, Lead, NumberField, Row, SettingsGate } from '../parts'
import { useSettingsPanel } from '../useSettingsPanel'
import type { LogLevel, SettingSource } from '../settingsApi'

const LOG_LEVELS: { value: LogLevel; label: string }[] = [
  { value: 'ERROR', label: 'Errors' },
  { value: 'WARNING', label: 'Warnings' },
  { value: 'INFO', label: 'Normal' },
  { value: 'DEBUG', label: 'Everything' },
]

function Source({ source, flag, env }: { source: SettingSource; flag: string; env: string }) {
  const how = source === 'flag' ? `${SOURCE_TEXT.flag} (${flag})` : source === 'env' ? `${SOURCE_TEXT.env} (${env})` : SOURCE_TEXT[source]
  return <span data-testid="setting-source">Set when the server starts: {how}.</span>
}

export function AdvancedPanel() {
  const panel = useSettingsPanel()
  const [problem, setProblem] = useState<string | null>(null)
  const s = panel.settings
  const overridden = (name: string) => s?.overridden.includes(name)

  const copy = async (text: string) => {
    try {
      await navigator.clipboard.writeText(text)
      toast('Copied the folder’s path')
    } catch {
      toast.error('The browser did not allow copying. Select the path and copy it.')
    }
  }

  return (
    <>
      <Lead>Where the app keeps your books and how the local server runs.</Lead>
      <SettingsGate panel={panel}>
        {s && (
          <>
            <Group>
              <Row
                label="Library folder"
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
                  <Copy /> Copy path
                </Button>
              </Row>
              <Row
                label="Address"
                hint={
                  <>
                    <span className="font-mono text-foreground/80" data-testid="address">
                      {s.host.value}:{s.port.value === 0 ? 'any free port' : s.port.value}
                    </span>{' '}
                    {s.host.value === '127.0.0.1' || s.host.value === 'localhost' || s.host.value === '::1'
                      ? 'Only this computer can connect.'
                      : 'Other computers on the network may connect.'}
                    <br />
                    <Source source={s.host.source} flag="--host" env="OBT_HOST" /> {s.port.source !== s.host.source && <>Port: {SOURCE_TEXT[s.port.source]}.</>}
                  </>
                }
              >
                <span />
              </Row>
            </Group>
            <Group>
              <Row
                label="Log detail"
                htmlFor="adv-log"
                hint={
                  overridden('log_level') ? (
                    <>
                      <Cmd>OBT_LOG_LEVEL</Cmd> sets it while the server runs; this choice applies when the server starts without it.
                    </>
                  ) : (
                    'What the log in the library folder records. Applies at once.'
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
                      <SelectItem key={l.value} value={l.value}>
                        {l.label}
                      </SelectItem>
                    ))}
                    {!LOG_LEVELS.some((l) => l.value === s.log_level) && <SelectItem value={s.log_level}>{s.log_level}</SelectItem>}
                  </SelectContent>
                </Select>
              </Row>
              <Row
                label="Largest book to add"
                htmlFor="adv-upload"
                hint="Bigger files are refused when you add them."
                error={problem ?? panel.error('max_upload_mb')}
              >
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
            {s.restart_required && (
              <Alert tone="warn">
                <p>
                  Restart the server (stop it and run <Cmd>obt serve</Cmd> again) for the change to apply.
                </p>
              </Alert>
            )}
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
