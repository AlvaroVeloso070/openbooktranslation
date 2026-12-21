/** Building blocks of the settings panels, in the style of macOS System Settings. */
import { AlertCircle, Loader2, RotateCcw } from 'lucide-react'
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { useT } from '@/i18n'
import { numberProblem, type SchemaField } from '@/lib/pipelineDefaults'
import { cn } from '@/lib/utils'
import { useAppSettings } from '@/stores/appSettings'
import type { SettingsPanel } from './useSettingsPanel'

export function Group({ title, description, children }: { title?: string; description?: string; children: ReactNode }) {
  return (
    <section>
      {title && <h3 className="text-[0.92rem] font-semibold">{title}</h3>}
      {description && <p className="mt-0.5 text-[0.85rem] text-muted-foreground">{description}</p>}
      <div className={cn('divide-y divide-border rounded-xl border border-border bg-card/50', title && 'mt-3')}>{children}</div>
    </section>
  )
}

export function Row({
  label,
  hint,
  children,
  htmlFor,
  id,
  error,
}: {
  label: string
  hint?: ReactNode
  children: ReactNode
  htmlFor?: string
  id?: string
  /** A problem with the value (shown under the label, in red). */
  error?: string | null
}) {
  return (
    <div className="flex items-center justify-between gap-6 px-4 py-3">
      <div className="min-w-0">
        <label id={id} htmlFor={htmlFor} className="text-[0.92rem]">
          {label}
        </label>
        {hint && <p className="mt-0.5 text-[0.8rem] leading-relaxed text-muted-foreground">{hint}</p>}
        {error && (
          <p className="mt-1 text-[0.8rem] leading-relaxed text-destructive" role="alert">
            {error}
          </p>
        )}
      </div>
      <div className="shrink-0">{children}</div>
    </div>
  )
}

export function Cmd({ children }: { children: ReactNode }) {
  return <code className="rounded bg-foreground/[0.07] px-1 py-0.5 font-mono text-[0.78rem] text-foreground/90">{children}</code>
}

/** Text from the server with `backticks` shown as commands. */
export function WithCommands({ text }: { text: string }) {
  return (
    <>
      {text
        .split(/(`[^`]+`)/)
        .map((part, i) => (part.startsWith('`') && part.endsWith('`') && part.length > 2 ? <Cmd key={i}>{part.slice(1, -1)}</Cmd> : part))}
    </>
  )
}

/** A note under a group: what a panel's values apply to. */
export function Lead({ children }: { children: ReactNode }) {
  return <p className="text-[0.88rem] leading-relaxed text-muted-foreground">{children}</p>
}

export function Alert({ children, tone = 'danger' }: { children: ReactNode; tone?: 'danger' | 'warn' | 'info' }) {
  return (
    <div
      role={tone === 'danger' ? 'alert' : 'status'}
      className={cn(
        'flex gap-2.5 rounded-lg border px-3 py-2.5 text-[0.85rem] leading-relaxed',
        tone === 'danger' && 'border-destructive/30 bg-destructive/8',
        tone === 'warn' && 'border-warn/30 bg-warn/8',
        tone === 'info' && 'border-border bg-foreground/[0.03]',
      )}
    >
      <AlertCircle className={cn('mt-0.5 size-4 shrink-0', tone === 'danger' ? 'text-destructive' : tone === 'warn' ? 'text-warn' : 'text-muted-foreground')} />
      <div className="min-w-0 flex-1">{children}</div>
    </div>
  )
}

/** Shows the panel once the settings are loaded; a spinner before, and the error with "Try again". */
export function SettingsGate({ panel, children }: { panel: SettingsPanel; children: ReactNode }) {
  const t = useT()
  if (panel.settings) return <>{children}</>
  if (panel.status === 'error')
    return (
      <Alert>
        <p>
          {t.settings.parts.loadFailed} {panel.loadError?.message}
        </p>
        <Button size="sm" variant="outline" className="mt-2" onClick={() => void useAppSettings.getState().load()}>
          {t.common.retry}
        </Button>
      </Alert>
    )
  return (
    <div className="grid place-items-center py-12 text-muted-foreground" role="status">
      <Loader2 className="size-5 animate-spin" aria-label={t.settings.dialog.loading} />
    </div>
  )
}

/**
 * A number input that saves on Enter or when it loses focus, after checking the value against
 * the pipeline schema's bounds (`field`, else `fallback`). A valid value still being typed is
 * also saved when the field goes away without losing focus first (the window closed with Escape
 * or a click outside), so a change is never dropped silently.
 */
export function NumberField({
  id,
  value,
  onCommit,
  field,
  fallback,
  step,
  disabled,
  className,
  onProblem,
}: {
  id: string
  value: number
  onCommit: (value: number) => void
  field: SchemaField | null
  fallback: { min: number; max: number }
  step?: number
  disabled?: boolean
  className?: string
  /** The local problem with the draft (or null), for the row's error line. */
  onProblem: (problem: string | null) => void
}) {
  const [draft, setDraft] = useState(String(value))
  const [editing, setEditing] = useState(false)
  const shown = editing ? draft : String(value)
  // What the unmount needs, as it was at the last render.
  const latest = useRef({ draft, editing, value, field, fallback, onCommit })
  useEffect(() => {
    latest.current = { draft, editing, value, field, fallback, onCommit }
  })
  useEffect(
    () => () => {
      const { draft, editing, value, field, fallback, onCommit } = latest.current
      if (editing && draft !== String(value) && !numberProblem(draft, field, fallback)) onCommit(Number(draft))
    },
    [],
  )
  const commit = () => {
    setEditing(false)
    if (draft === String(value)) return onProblem(null)
    const problem = numberProblem(draft, field, fallback)
    onProblem(problem)
    if (problem) {
      setEditing(true)
      return
    }
    onCommit(Number(draft))
  }
  return (
    <Input
      id={id}
      type="number"
      inputMode="numeric"
      min={field?.minimum ?? fallback.min}
      max={field?.maximum ?? fallback.max}
      step={step}
      value={shown}
      disabled={disabled}
      onChange={(e) => {
        setEditing(true)
        setDraft(e.target.value)
      }}
      onFocus={() => setDraft(String(value))}
      onBlur={commit}
      onKeyDown={(e) => {
        if (e.key === 'Enter') commit()
      }}
      className={cn('h-8 w-24 tabular', className)}
    />
  )
}

/** "Use the approach's values": removes this panel's keys from `pipeline_defaults`. */
export function ResetDefaults({ panel, paths, presetLabel }: { panel: SettingsPanel; paths: string[]; presetLabel: string }) {
  const p = useT().settings.parts
  const any = paths.some((path) => panel.isSet(path))
  if (!any) return <p className="text-[0.8rem] text-muted-foreground">{p.follows(presetLabel)}</p>
  return (
    <div className="flex items-center justify-between gap-4">
      <p className="text-[0.8rem] text-muted-foreground">{p.changed(presetLabel)}</p>
      <Button size="sm" variant="ghost" onClick={() => void panel.resetDefaults(paths)}>
        <RotateCcw /> {p.useApproach}
      </Button>
    </div>
  )
}
