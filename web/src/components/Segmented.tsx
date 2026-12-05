/**
 * A macOS-style segmented control: a recessed track with the chosen segment raised. The raised
 * piece slides between segments. Built on Radix ToggleGroup for keyboard and screen readers.
 */
import { motion } from 'motion/react'
import { ToggleGroup as Primitive } from 'radix-ui'
import { useId, type ReactNode } from 'react'
import { cn } from '@/lib/utils'

export interface SegmentedItem<T extends string> {
  value: T
  label: ReactNode
  ariaLabel?: string
}

interface Props<T extends string> {
  value: T
  onValueChange: (value: T) => void
  items: SegmentedItem<T>[]
  size?: 'sm' | 'md'
  disabled?: boolean
  className?: string
  'aria-label'?: string
  /** Stretch segments to fill the width. */
  fill?: boolean
}

export function Segmented<T extends string>({ value, onValueChange, items, size = 'sm', disabled, className, fill, ...rest }: Props<T>) {
  const id = useId()
  return (
    <Primitive.Root
      type="single"
      value={value}
      onValueChange={(v) => v && onValueChange(v as T)}
      disabled={disabled}
      aria-label={rest['aria-label']}
      className={cn(
        'inline-flex items-center rounded-[7px] bg-foreground/[0.06] p-[2px] dark:bg-black/25',
        size === 'sm' ? 'h-7' : 'h-8',
        fill && 'flex w-full',
        disabled && 'opacity-50',
        className,
      )}
    >
      {items.map((item) => {
        const active = item.value === value
        return (
          <Primitive.Item
            key={item.value}
            value={item.value}
            aria-label={item.ariaLabel}
            className={cn(
              'relative flex h-full items-center justify-center gap-1.5 rounded-[5px] px-2.5 text-[0.85rem] outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring [&_svg]:size-3.5',
              active ? 'text-foreground' : 'text-muted-foreground hover:text-foreground',
              fill && 'flex-1',
            )}
          >
            {active && (
              <motion.span
                layoutId={`seg-${id}`}
                className="absolute inset-0 rounded-[5px] bg-raised shadow-[0_1px_2px_rgb(0_0_0/0.12),0_0_0_0.5px_rgb(0_0_0/0.06)] dark:bg-white/[0.11] dark:shadow-[0_1px_2px_rgb(0_0_0/0.35)]"
                transition={{ type: 'spring', stiffness: 500, damping: 38 }}
              />
            )}
            <span className="relative flex items-center gap-1.5 whitespace-nowrap">{item.label}</span>
          </Primitive.Item>
        )
      })}
    </Primitive.Root>
  )
}
