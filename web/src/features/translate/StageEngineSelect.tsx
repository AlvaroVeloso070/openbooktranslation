/**
 * The engine of one stage of the work (analysis, review): "Same as translation" or "Another
 * model", which reveals the same select as a book's engine. Choosing "Another model" starts from
 * the translation engine and model, so a valid `{id, model}` is saved at once; `null` means the
 * translation engine (the key is left out). Used by Settings → Models and a book's settings.
 */
import { Segmented } from '@/components/Segmented'
import { useT } from '@/i18n'
import { cn } from '@/lib/utils'
import { useEngines } from '@/stores/engines'
import { EngineModelSelect } from './EngineModelSelect'

export interface StageEngineValue {
  id: string
  model?: string | null
}

type Choice = 'same' | 'other'

interface Props {
  /** The stage's own engine, or none (the translation engine). */
  value: StageEngineValue | null | undefined
  /** The translation engine and model (the model may be empty: the engine's own default). */
  fallback: { engine: string; model: string }
  onChange: (value: { id: string; model: string | null } | null) => void
  /** Accessible name, e.g. "Review model": names the choice and the select. */
  label: string
  /** DOM id of the select. */
  id?: string
  disabled?: boolean
  className?: string
  /** `start` lines the controls up on the left (a sheet), `end` on the right (a settings row). */
  align?: 'start' | 'end'
}

export function StageEngineSelect({ value, fallback, onChange, label, id, disabled, className, align = 'end' }: Props) {
  const t = useT().settings.models
  const list = useEngines((s) => (value ? s.models[value.id] : undefined))
  // No model saved with the engine: the engine's own default.
  const model = value?.model ?? list?.models.find((m) => m.default)?.id ?? ''
  return (
    <div className={cn('flex flex-col gap-2', align === 'end' ? 'items-end' : 'items-start', className)}>
      <Segmented<Choice>
        aria-label={label}
        value={value ? 'other' : 'same'}
        disabled={disabled}
        onValueChange={(choice) => {
          if (choice === 'same') return value ? onChange(null) : undefined
          if (!value) onChange({ id: fallback.engine, model: fallback.model || null })
        }}
        items={[
          { value: 'same', label: t.same },
          { value: 'other', label: t.other },
        ]}
      />
      {value && (
        <EngineModelSelect
          id={id}
          label={label}
          engine={value.id}
          model={model}
          disabled={disabled}
          className={align === 'start' ? 'w-full' : undefined}
          onChange={(engine, model) => onChange({ id: engine, model: model || null })}
        />
      )}
    </div>
  )
}
