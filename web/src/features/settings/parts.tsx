/** Building blocks of the settings panels, in the style of macOS System Settings. */
import { Hourglass } from 'lucide-react'
import type { ReactNode } from 'react'
import { cn } from '@/lib/utils'

export function Group({ title, description, children }: { title?: string; description?: string; children: ReactNode }) {
  return (
    <section>
      {title && <h3 className="text-[0.92rem] font-semibold">{title}</h3>}
      {description && <p className="mt-0.5 text-[0.85rem] text-muted-foreground">{description}</p>}
      <div className={cn('divide-y divide-border rounded-xl border border-border bg-card/50', title && 'mt-3')}>{children}</div>
    </section>
  )
}

export function Row({ label, hint, children, htmlFor, id }: { label: string; hint?: ReactNode; children: ReactNode; htmlFor?: string; id?: string }) {
  return (
    <div className="flex items-center justify-between gap-6 px-4 py-3">
      <div className="min-w-0">
        <label id={id} htmlFor={htmlFor} className="text-[0.92rem]">
          {label}
        </label>
        {hint && <p className="mt-0.5 text-[0.8rem] leading-relaxed text-muted-foreground">{hint}</p>}
      </div>
      <div className="shrink-0">{children}</div>
    </div>
  )
}

export function Cmd({ children }: { children: ReactNode }) {
  return <code className="rounded bg-foreground/[0.07] px-1 py-0.5 font-mono text-[0.78rem] text-foreground/90">{children}</code>
}

/**
 * TEMPORARY (E13 phase 1): a settings panel whose data comes from endpoints that E12 adds. It
 * says what the panel will hold and shows no made-up values. Each panel file replaces it once
 * its endpoints exist.
 */
export function NotWiredYet({ summary, endpoints }: { summary: string; endpoints: string[] }) {
  return (
    <div className="rounded-xl border border-dashed border-border px-5 py-6" data-placeholder="E12">
      <div className="flex items-start gap-3">
        <Hourglass className="mt-0.5 size-4 shrink-0 text-faint" />
        <div className="min-w-0">
          <p className="text-[0.92rem]">Not available yet</p>
          <p className="mt-1 text-[0.85rem] leading-relaxed text-muted-foreground">{summary}</p>
          <p className="mt-3 text-[0.78rem] text-faint">
            Waiting for{' '}
            {endpoints.map((e, i) => (
              <span key={e}>
                {i > 0 && ', '}
                <Cmd>{e}</Cmd>
              </span>
            ))}
            .
          </p>
        </div>
      </div>
    </div>
  )
}
