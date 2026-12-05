import type { ReactNode } from 'react'
import { cn } from '@/lib/utils'

/** A key in a hint or on a button. */
export function Kbd({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <kbd
      className={cn(
        'inline-flex h-[1.15rem] min-w-[1.15rem] items-center justify-center rounded-[4px] bg-foreground/[0.07] px-1 font-sans text-[0.72rem] text-muted-foreground',
        className,
      )}
    >
      {children}
    </kbd>
  )
}
