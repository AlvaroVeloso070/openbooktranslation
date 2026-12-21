/**
 * Meaning checks (E17, ADR 0017), the last group of the Quality panel. It sets the embedding
 * model of new books (`pipeline_defaults.embeddings`), with what that model needs on this machine:
 * the `embed` add-on for the in-app provider (installed in one click, ADR 0019), a download (in-app
 * or through Ollama), and Ollama running. It also holds the two other uses of embeddings: similar passages per request and varied
 * passages in the analysis.
 */
import { Check, Download as DownloadIcon, Loader2, Square } from 'lucide-react'
import { useState } from 'react'
import { Button } from '@/components/ui/button'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Switch } from '@/components/ui/switch'
import { AddonInstall } from '@/features/system/AddonInstall'
import { useAddons } from '@/features/system/addons'
import { useT } from '@/i18n'
import { formatBytes } from '@/lib/format'
import { schemaField } from '@/lib/pipelineDefaults'
import { Alert, Group, NumberField, Row } from '../parts'
import { ollamaHas, useEmbeddings, type Download, type EmbeddingsStatus, type Provider } from '../useEmbeddings'
import type { SettingsPanel } from '../useSettingsPanel'

const ACTIVE: Download['phase'][] = ['starting', 'running', 'cancelling']

const percent = (done: number | null | undefined, total: number | null | undefined) =>
  total && done !== null && done !== undefined ? Math.min(100, Math.round((done / total) * 100)) : null

export function EmbeddingsGroup({ panel }: { panel: SettingsPanel }) {
  const e = useT().settings.quality.embeddings
  const embeddings = useEmbeddings()
  const [problem, setProblem] = useState<string | null>(null)
  const provider = (panel.effective('embeddings.provider') as Provider | undefined) ?? 'none'
  const chosen = (panel.effective('embeddings.model') as string | null | undefined) ?? null
  const on = provider !== 'none'
  const error = (path: string) => panel.error(`pipeline_defaults.${path}`)
  const similar = (panel.effective('stages.translate.context.similar_blocks') as number | undefined) ?? 0
  const diverse = panel.effective('stages.analyze.sampling') === 'diverse'

  return (
    <Group title={e.title} description={e.description}>
      <Row label={e.provider} htmlFor="e-provider" hint={e.providerHints[provider]} error={error('embeddings') ?? error('embeddings.provider')}>
        <Select value={provider} onValueChange={(v) => void panel.setDefault('embeddings', { provider: v, model: null })}>
          <SelectTrigger id="e-provider" className="min-w-44">
            <SelectValue />
          </SelectTrigger>
          <SelectContent position="popper">
            <SelectItem value="none">{e.providers.none}</SelectItem>
            <SelectItem value="onnx">{e.providers.onnx}</SelectItem>
            <SelectItem value="ollama">{e.providers.ollama}</SelectItem>
            {provider === 'fake' && <SelectItem value="fake">{e.providers.fake}</SelectItem>}
          </SelectContent>
        </Select>
      </Row>
      {(provider === 'onnx' || provider === 'ollama') && <ModelRows panel={panel} provider={provider} chosen={chosen} embeddings={embeddings} />}
      <Row label={e.similar} htmlFor="e-similar" hint={on ? e.similarHint : e.needsModel} error={problem ?? error('stages.translate.context.similar_blocks')}>
        <NumberField
          id="e-similar"
          value={similar}
          onCommit={(v) => void panel.setDefault('stages.translate.context.similar_blocks', v)}
          field={schemaField(panel.schema, 'stages.translate.context.similar_blocks')}
          fallback={{ min: 0, max: 10 }}
          disabled={!on}
          onProblem={setProblem}
        />
      </Row>
      <Row label={e.diverse} htmlFor="e-diverse" hint={on ? e.diverseHint : e.needsModel} error={error('stages.analyze.sampling')}>
        <Switch
          id="e-diverse"
          checked={diverse}
          disabled={!on}
          onCheckedChange={(v) => void panel.setDefault('stages.analyze.sampling', v ? 'diverse' : 'openings')}
        />
      </Row>
    </Group>
  )
}

function ModelRows({
  panel,
  provider,
  chosen,
  embeddings,
}: {
  panel: SettingsPanel
  provider: 'onnx' | 'ollama'
  chosen: string | null
  embeddings: ReturnType<typeof useEmbeddings>
}) {
  const t = useT()
  const e = t.settings.quality.embeddings
  const { status } = embeddings
  if (!status)
    return (
      <div className="px-4 py-3">
        {embeddings.error ? (
          <Alert tone="warn">
            <p>
              {e.statusFailed} {embeddings.error}
            </p>
            <Button size="sm" variant="outline" className="mt-2" onClick={() => void embeddings.load()}>
              {t.common.retry}
            </Button>
          </Alert>
        ) : (
          <Loader2 className="size-4 animate-spin text-muted-foreground" aria-label={e.checking} />
        )}
      </div>
    )
  const model = chosen ?? (provider === 'onnx' ? (status.onnx_models.find((m) => m.default)?.name ?? '') : status.ollama_default)
  const options = provider === 'onnx' ? status.onnx_models.map((m) => m.name) : [...new Set([...status.ollama_suggested, model])]
  const recommended = provider === 'onnx' ? status.onnx_models.find((m) => m.default)?.name : status.ollama_default
  const label = (name: string) => (name === recommended ? `${name} (${e.recommended})` : name)
  return (
    <>
      <Row label={e.model} htmlFor="e-model" error={panel.error('pipeline_defaults.embeddings.model')}>
        <Select value={model} onValueChange={(v) => void panel.setDefault('embeddings.model', v)}>
          <SelectTrigger id="e-model" className="max-w-[26rem] min-w-44">
            <SelectValue />
          </SelectTrigger>
          <SelectContent position="popper">
            {options.map((name) => (
              <SelectItem key={name} value={name}>
                {label(name)}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </Row>
      <div className="space-y-3 px-4 py-3">
        <EmbeddingModelState provider={provider} model={model} status={status} embeddings={embeddings} />
      </div>
    </>
  )
}

/** The first-run assistant installs the add-on when it finishes (one restart), not at once. */
export interface DeferredInstall {
  on: boolean
  onChange: (on: boolean) => void
}

/**
 * The chosen model's state on this machine: ready, or a Download with progress (also used by the
 * first-run assistant, which passes `deferInstall` to install the add-on when it finishes).
 */
export function EmbeddingModelState({
  provider,
  model,
  status,
  embeddings,
  deferInstall,
}: {
  provider: 'onnx' | 'ollama'
  model: string
  status: EmbeddingsStatus
  embeddings: ReturnType<typeof useEmbeddings>
  deferInstall?: DeferredInstall
}) {
  const t = useT()
  const e = t.settings.quality.embeddings
  const { download } = embeddings
  const active = ACTIVE.includes(download.phase)
  const extraMissing = provider === 'onnx' && !status.extra_installed
  const info = status.onnx_models.find((m) => m.name === model)
  const ready = provider === 'onnx' ? !!info?.downloaded : ollamaHas(status.ollama_models, model)
  const ollamaOff = provider === 'ollama' && status.ollama_models === null
  // Size and licence go in the status line: the select keeps to the names, which are long.
  const details = info ? `${formatBytes(info.size)} · ${info.license}` : ''
  const finished = download.name === model && (download.phase === 'failed' || download.phase === 'cancelled')

  return (
    <>
      {extraMissing && (
        <Alert tone="warn">
          <p>{e.extraMissing}</p>
          {deferInstall ? <InstallOnFinish deferInstall={deferInstall} /> : <AddonInstall name="embed" busy={active} />}
        </Alert>
      )}
      {active ? (
        <DownloadProgress download={download} onCancel={() => void embeddings.cancel()} />
      ) : ollamaOff ? (
        <p className="text-[0.85rem] text-muted-foreground">{e.ollamaOff}</p>
      ) : ready ? (
        <p className="flex items-center gap-2 text-[0.85rem] text-ok" role="status">
          <Check className="size-4" aria-hidden />
          {provider === 'onnx' ? e.downloaded(details) : e.inOllama}
        </p>
      ) : (
        <div className="flex items-center justify-between gap-4">
          <p className="text-[0.85rem] text-muted-foreground">{provider === 'onnx' && info ? e.notDownloaded(details) : e.notInOllama}</p>
          <Button size="sm" onClick={() => void embeddings.start(provider, model)}>
            <DownloadIcon /> {e.download}
          </Button>
        </div>
      )}
      {finished && !active && download.message && <Alert tone={download.phase === 'failed' ? 'danger' : 'warn'}>{download.message}</Alert>}
    </>
  )
}

function InstallOnFinish({ deferInstall }: { deferInstall: DeferredInstall }) {
  const t = useT()
  const { addons, error } = useAddons()
  if (error || !addons) return null
  if (!addons.can_install) return <p className="mt-1 text-[0.82rem] leading-relaxed text-muted-foreground">{t.shell.addons.byHand}</p>
  return (
    <label className="mt-2 flex items-center gap-2.5 text-[0.85rem]">
      <Switch checked={deferInstall.on} onCheckedChange={deferInstall.onChange} />
      {t.settings.quality.embeddings.installOnFinish}
    </label>
  )
}

function DownloadProgress({ download, onCancel }: { download: Download; onCancel: () => void }) {
  const s = useT().settings.setup
  const name = download.name ?? ''
  const { progress } = download
  const value = percent(progress?.completed, progress?.total)
  const bytes =
    progress?.total && progress.completed !== null && progress.completed !== undefined
      ? `${formatBytes(progress.completed)} / ${formatBytes(progress.total)}`
      : (progress?.status ?? s.starting)
  return (
    <div className="space-y-2">
      <p className="flex items-center gap-2 text-[0.85rem]" role="status">
        <Loader2 className="size-4 animate-spin text-muted-foreground" aria-hidden />
        {s.downloading(name)}
      </p>
      <div
        role="progressbar"
        aria-label={s.downloadingLabel(name)}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={value ?? undefined}
        className="h-1.5 overflow-hidden rounded-full bg-foreground/[0.08]"
      >
        <div className="h-full rounded-full bg-primary transition-[width] duration-300" style={{ width: `${value ?? 0}%` }} />
      </div>
      <div className="flex items-center justify-between gap-4">
        <p className="text-[0.8rem] text-muted-foreground tabular">
          {bytes}
          {value !== null && ` · ${value}%`}
        </p>
        <Button size="sm" variant="outline" onClick={onCancel} disabled={download.phase === 'cancelling'}>
          {download.phase === 'cancelling' ? <Loader2 className="animate-spin" /> : <Square />} {s.cancelDownload}
        </Button>
      </div>
    </div>
  )
}
