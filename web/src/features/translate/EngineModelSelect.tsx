/**
 * One select for "which engine, which model", grouped by engine. Engines a health check found not
 * set up are listed but disabled, with what to do about it, so people see every option they have.
 * Health is checked when the select opens (see `@/stores/engines`), never under the fake-engine override.
 */
import { Cloud, Cpu, FlaskConical, KeyRound, Loader2, SquareTerminal } from 'lucide-react'
import { useEffect } from 'react'
import { Select, SelectContent, SelectGroup, SelectItem, SelectLabel, SelectSeparator, SelectTrigger, SelectValue } from '@/components/ui/select'
import type { EngineOut } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { engineReady, HEALTH_TTL_MS, modelName, useEngines } from '@/stores/engines'
import { useServer } from '@/stores/server'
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

const ENGINE_KIND_LABEL: Record<EngineKind, string> = {
  subscription: 'Your subscription',
  cli: 'Its own sign-in',
  api: 'API key',
  local: 'On this computer',
  test: 'For testing',
}

/** What a failed health check means, in a few words. */
const HEALTH_LABEL = {
  ok: 'Ready',
  not_installed: 'Not installed',
  auth_required: 'Needs setup',
  error: 'Not responding',
} as const

const ICON: Record<EngineKind, typeof Cloud> = { subscription: Cloud, cli: SquareTerminal, api: KeyRound, local: Cpu, test: FlaskConical }

const SEP = '|'
const selectValue = (engine: string, model: string) => `${engine}${SEP}${model}`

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

  return (
    <Select
      value={selectValue(engine, model)}
      onValueChange={(v) => {
        const [e, m] = parse(v)
        onChange(e, m)
      }}
      onOpenChange={(open) => {
        if (open && checksAllowed) for (const e of engines) void useEngines.getState().check(e.id, HEALTH_TTL_MS)
      }}
      disabled={disabled}
    >
      <SelectTrigger id={id} aria-label="Engine and model" className={cn('min-w-56', className)}>
        <SelectValue>
          <span className="flex min-w-0 items-center gap-2">
            <Icon className="size-3.5 text-muted-foreground" />
            <span className="truncate">{current?.display_name ?? engine}</span>
            <span className="truncate text-muted-foreground">{modelName(models[engine], model)}</span>
          </span>
        </SelectValue>
      </SelectTrigger>
      <SelectContent position="popper" className="max-w-[26rem] min-w-72">
        {override && <p className="px-3 pt-2 pb-1 text-xs text-warn">Demo mode: every job runs on the fake engine, whatever is chosen here.</p>}
        {engines.length === 0 && <p className="px-3 py-2 text-sm text-muted-foreground">Loading the engines…</p>}
        {engines.map((en, i) => {
          const entry = health[en.id]
          const ready = engineReady(entry)
          const result = entry?.result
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
                  {entry?.checking && <Loader2 className="size-3 animate-spin" aria-label="Checking" />}
                  {ready || !result ? ENGINE_KIND_LABEL[engineKind(en)] : HEALTH_LABEL[result.status]}
                </span>
              </SelectLabel>
              {!ready && result && (
                <p className="px-2 pb-1.5 text-xs leading-relaxed text-muted-foreground">
                  {result.message && <span className="block">{result.message}</span>}
                  <CodeText text={result.hint ?? en.setup_hint} />
                </p>
              )}
              {[...items, ...extra].map((m) => (
                <SelectItem key={m.id} value={selectValue(en.id, m.id)} disabled={!ready && en.id !== engine} className="*:[span]:last:flex-1">
                  <span>{m.display_name}</span>
                  {m.default && <span className="ml-auto pl-6 text-xs text-muted-foreground">Default</span>}
                </SelectItem>
              ))}
              {list && items.length === 0 && extra.length === 0 && (
                <p className="px-2 pb-1.5 text-xs text-muted-foreground">{list.unavailable_reason ?? 'No models found.'}</p>
              )}
            </SelectGroup>
          )
        })}
      </SelectContent>
    </Select>
  )
}
