/**
 * One select for "which engine, which model", grouped by engine. Only engines that are set up are
 * listed: one a health check found not installed, not signed in or not answering is left out, with
 * an item that opens Settings → Engines to set it up. Exceptions: the book's own engine (shown
 * with what is wrong) and an Ollama that is installed but stopped, listed with a "Start Ollama"
 * item (a translation with it starts it too). Health is checked when the select opens (see
 * `@/stores/engines`), never under the fake-engine override; an engine not checked yet is listed.
 * The fake engine is for tests and demos: listed only under that override or when the book uses it.
 */
import { Cloud, Cpu, FlaskConical, KeyRound, Loader2, Play, Settings2, SquareTerminal } from 'lucide-react'
import { useEffect } from 'react'
import { Select, SelectContent, SelectGroup, SelectItem, SelectLabel, SelectSeparator, SelectTrigger, SelectValue } from '@/components/ui/select'
import { useT } from '@/i18n'
import type { EngineOut } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { startOllama } from '@/features/engineSetup/hooks'
import { engineListed, engineReady, HEALTH_TTL_MS, modelName, useEngines } from '@/stores/engines'
import { useServer } from '@/stores/server'
import { useUi } from '@/stores/ui'
import { CodeText } from './CodeText'

type EngineKind = 'subscription' | 'cli' | 'api' | 'local' | 'test'

function engineKind(engine: EngineOut): EngineKind {
  if (engine.subscription_based) return 'subscription'
  if (engine.id === 'fake') return 'test'
  if (engine.id === 'ollama') return 'local'
  // A vendor's command-line tool signs in on its own (a plan or a key, ADR 0002).
  if (engine.id.endsWith('-cli')) return 'cli'
  return 'api'
}

const ICON: Record<EngineKind, typeof Cloud> = { subscription: Cloud, cli: SquareTerminal, api: KeyRound, local: Cpu, test: FlaskConical }

const SEP = '|'
const selectValue = (engine: string, model: string) => `${engine}${SEP}${model}`
/** Items that act instead of choosing (no engine id contains the separator). */
const START_OLLAMA = `${SEP}start-ollama`
const SET_UP = `${SEP}set-up`

function parse(value: string): [string, string] {
  const at = value.indexOf(SEP)
  return [value.slice(0, at), value.slice(at + 1)]
}

interface Props {
  engine: string
  model: string
  onChange: (engine: string, model: string) => void
  className?: string
  disabled?: boolean
  id?: string
}

export function EngineModelSelect({ engine, model, onChange, className, disabled, id }: Props) {
  // How each engine signs in (`kinds`), and what a failed health check means (`health`).
  const t = useT().translate.select
  const engines = useEngines((s) => s.engines)
  const models = useEngines((s) => s.models)
  const health = useEngines((s) => s.health)
  const override = useServer((s) => s.health?.engine_override ?? null)
  const serverKnown = useServer((s) => s.health !== null)

  useEffect(() => {
    void useEngines.getState().loadAll()
  }, [])

  const current = engines.find((e) => e.id === engine)
  const Icon = current ? ICON[engineKind(current)] : Cloud
  const checksAllowed = serverKnown && override === null
  const offered = engines.filter((e) => e.id !== 'fake' || override === 'fake' || e.id === engine)
  const listed = offered.filter((e) => engineListed(health[e.id], e.id === engine))
  const hidden = listed.length < offered.length

  return (
    <Select
      value={selectValue(engine, model)}
      onValueChange={(v) => {
        if (v === START_OLLAMA) return void startOllama()
        if (v === SET_UP) return useUi.getState().openSettings('engines')
        const [e, m] = parse(v)
        onChange(e, m)
      }}
      onOpenChange={(open) => {
        if (open && checksAllowed) for (const e of engines) void useEngines.getState().check(e.id, HEALTH_TTL_MS)
      }}
      disabled={disabled}
    >
      <SelectTrigger id={id} aria-label={t.label} className={cn('min-w-56', className)}>
        <SelectValue>
          <span className="flex min-w-0 items-center gap-2">
            <Icon className="size-3.5 text-muted-foreground" />
            <span className="truncate">{current?.display_name ?? engine}</span>
            <span className="truncate text-muted-foreground">{modelName(models[engine], model)}</span>
          </span>
        </SelectValue>
      </SelectTrigger>
      <SelectContent position="popper" className="max-w-[26rem] min-w-72">
        {override && <p className="px-3 pt-2 pb-1 text-xs text-warn">{t.demoMode}</p>}
        {engines.length === 0 && <p className="px-3 py-2 text-sm text-muted-foreground">{t.loading}</p>}
        {listed.map((en, i) => {
          const entry = health[en.id]
          const ready = engineReady(entry)
          const result = entry?.result
          const canStart = !ready && result?.can_start === true
          const list = models[en.id]
          const items = list?.models ?? []
          // The model is free text in pipeline.yaml: keep the current one selectable.
          const extra = en.id === engine && !items.some((m) => m.id === model) ? [{ id: model, display_name: model, default: false }] : []
          return (
            <SelectGroup key={en.id} data-engine={en.id}>
              {i > 0 && <SelectSeparator />}
              <SelectLabel className="flex items-center justify-between gap-4">
                <span className="font-medium text-foreground/80">{en.display_name}</span>
                <span className={cn('flex items-center gap-1 text-xs', ready ? 'text-faint' : 'text-warn')}>
                  {entry?.checking && <Loader2 className="size-3 animate-spin" aria-label={t.checking} />}
                  {ready || !result ? t.kinds[engineKind(en)] : t.health[result.status]}
                </span>
              </SelectLabel>
              {canStart ? (
                <>
                  <p className="px-2 pb-1.5 text-xs leading-relaxed text-muted-foreground">{t.ollamaStopped}</p>
                  <SelectItem value={START_OLLAMA}>
                    <Play className="size-3.5" /> {t.startOllama}
                  </SelectItem>
                </>
              ) : (
                !ready &&
                result && (
                  <p className="px-2 pb-1.5 text-xs leading-relaxed text-muted-foreground">
                    {result.message && <span className="block">{result.message}</span>}
                    <CodeText text={result.hint ?? en.setup_hint} />
                  </p>
                )
              )}
              {[...items, ...extra].map((m) => (
                <SelectItem key={m.id} value={selectValue(en.id, m.id)} disabled={!ready && en.id !== engine} className="*:[span]:last:flex-1">
                  <span>{m.display_name}</span>
                  {m.default && <span className="ml-auto pl-6 text-xs text-muted-foreground">{t.default}</span>}
                </SelectItem>
              ))}
              {list && items.length === 0 && extra.length === 0 && !canStart && (
                <p className="px-2 pb-1.5 text-xs text-muted-foreground">{list.unavailable_reason ?? t.noModels}</p>
              )}
            </SelectGroup>
          )
        })}
        {hidden && (
          <>
            <SelectSeparator />
            <SelectItem value={SET_UP} className="text-muted-foreground">
              <Settings2 className="size-3.5" /> {t.setUpMore}
            </SelectItem>
          </>
        )}
      </SelectContent>
    </Select>
  )
}
