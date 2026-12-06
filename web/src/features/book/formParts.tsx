/** Building blocks of the book's sheets (Book settings, Glossary and style). */
import { useId, type ReactNode } from 'react'
import { Label } from '@/components/ui/label'
import { fieldId } from '@/lib/configForm'
import { cn } from '@/lib/utils'

/** A titled part of a sheet. `aside` goes after the title (a count, for example), outside the heading. */
export function Section({ title, description, aside, children }: { title: string; description?: string; aside?: ReactNode; children: ReactNode }) {
  const id = useId()
  return (
    <section aria-labelledby={id} className="space-y-4">
      <div>
        <div className="flex items-baseline gap-2">
          <h3 id={id} className="text-[0.92rem] font-semibold">
            {title}
          </h3>
          {aside}
        </div>
        {description && <p className="mt-0.5 text-[0.82rem] text-muted-foreground">{description}</p>}
      </div>
      {children}
    </section>
  )
}

/** A labelled control with a hint and the server's error. `inline` puts the control beside the label. */
export function Field({
  label,
  path,
  hint,
  error,
  inline,
  children,
}: {
  label: string
  path: string
  hint?: ReactNode
  error?: string
  inline?: boolean
  children: ReactNode
}) {
  const id = fieldId(path)
  return (
    <div className="space-y-1.5">
      <div className={cn(inline ? 'flex items-center justify-between gap-4' : 'space-y-2')}>
        <Label htmlFor={id}>{label}</Label>
        {children}
      </div>
      {hint && !error && <div className="text-xs leading-relaxed text-muted-foreground">{hint}</div>}
      {error && (
        <p id={`${id}-error`} className="text-xs text-destructive">
          {error}
        </p>
      )}
    </div>
  )
}
