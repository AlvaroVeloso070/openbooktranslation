/**
 * One select for "which engine, which model", grouped by engine. Engines that are not set up are
 * listed but disabled, with what to do about it, so people can see every option they have.
 */
import { Cpu, Cloud, KeyRound } from 'lucide-react'
import type { EngineId } from '@/api/types'
import { Select, SelectContent, SelectGroup, SelectItem, SelectLabel, SelectSeparator, SelectTrigger, SelectValue } from '@/components/ui/select'
import { ENGINES, ENGINE_KIND_LABEL, MODELS, engineById, modelLabel } from '@/mocks/engines'
import { useSettings } from '@/stores/settings'
import { cn } from '@/lib/utils'

const ICON = { subscription: Cloud, api: KeyRound, local: Cpu }

const HEALTH_HINT = {
  not_installed: 'Not installed',
  auth_required: 'Needs setup',
  error: 'Not responding',
  ok: '',
} as const

interface Props {
  engine: EngineId
  model: string
  onChange: (engine: EngineId, model: string) => void
  className?: string
  disabled?: boolean
  id?: string
}

export function EngineModelSelect({ engine, model, onChange, className, disabled, id }: Props) {
  const health = useSettings((s) => s.health)
  const e = engineById(engine)
  const Icon = ICON[e.kind]
  return (
    <Select
      value={`${engine}|${model}`}
      onValueChange={(v) => {
        const [eng, mod] = v.split('|') as [EngineId, string]
        onChange(eng, mod)
      }}
      disabled={disabled}
    >
      <SelectTrigger id={id} className={cn('min-w-56', className)}>
        <SelectValue>
          <span className="flex items-center gap-2">
            <Icon className="size-3.5 text-muted-foreground" />
            <span>{e.display_name}</span>
            <span className="text-muted-foreground">{modelLabel(engine, model)}</span>
          </span>
        </SelectValue>
      </SelectTrigger>
      <SelectContent position="popper" className="min-w-72">
        {ENGINES.map((en, i) => {
          const status = health[en.id]
          const ready = status === 'ok'
          return (
            <SelectGroup key={en.id}>
              {i > 0 && <SelectSeparator />}
              <SelectLabel className="flex items-center justify-between gap-4">
                <span className="font-medium text-foreground/80">{en.display_name}</span>
                <span className={cn('text-xs', ready ? 'text-faint' : 'text-warn')}>{ready ? ENGINE_KIND_LABEL[en.kind] : HEALTH_HINT[status]}</span>
              </SelectLabel>
              {MODELS[en.id].map((m) => (
                <SelectItem key={m.id} value={`${en.id}|${m.id}`} disabled={!ready} className="*:[span]:last:flex-1">
                  <span>{m.label}</span>
                  {m.hint && <span className="ml-auto pl-6 text-xs text-muted-foreground">{m.hint}</span>}
                </SelectItem>
              ))}
            </SelectGroup>
          )
        })}
      </SelectContent>
    </Select>
  )
}

/** Just the model, for one engine (Settings → Engines). */
export function ModelSelect({ engine, value, onChange, id }: { engine: EngineId; value: string; onChange: (m: string) => void; id?: string }) {
  return (
    <Select value={value} onValueChange={onChange}>
      <SelectTrigger id={id} className="min-w-48">
        <SelectValue />
      </SelectTrigger>
      <SelectContent position="popper">
        {MODELS[engine].map((m) => (
          <SelectItem key={m.id} value={m.id} className="*:[span]:last:flex-1">
            <span>{m.label}</span>
            {m.hint && <span className="ml-auto pl-6 text-xs text-muted-foreground">{m.hint}</span>}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}
