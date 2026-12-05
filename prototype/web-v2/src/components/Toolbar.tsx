import type { ReactNode } from 'react'
import { cn } from '@/lib/utils'

/** The unified title bar at the top of each screen, as in macOS apps: title left, actions right. */
export function Toolbar({ title, subtitle, children, className }: { title: ReactNode; subtitle?: ReactNode; children?: ReactNode; className?: string }) {
  return (
    <header className={cn('flex h-12 shrink-0 items-center gap-3 border-b border-border/70 px-5', className)}>
      <div className="flex min-w-0 items-baseline gap-2.5">
        <h1 className="truncate text-[1.02rem] font-semibold tracking-[-0.01em]">{title}</h1>
        {subtitle && <span className="truncate text-[0.9rem] text-muted-foreground">{subtitle}</span>}
      </div>
      <div className="ml-auto flex items-center gap-1.5">{children}</div>
    </header>
  )
}
