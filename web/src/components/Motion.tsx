import { animate, motion, useMotionValue, useReducedMotion, useTransform } from 'motion/react'
import { useEffect } from 'react'
import { intlLocale } from '@/i18n'
import { cn } from '@/lib/utils'

/** A number that counts to its new value instead of jumping. */
export function AnimatedNumber({
  value,
  format = (n) => Math.round(n).toLocaleString(intlLocale()),
  className,
}: {
  value: number
  format?: (n: number) => string
  className?: string
}) {
  const reduced = useReducedMotion()
  const mv = useMotionValue(value)
  const text = useTransform(mv, (v) => format(v))
  useEffect(() => {
    if (reduced) {
      mv.set(value)
      return
    }
    const controls = animate(mv, value, { duration: 0.6, ease: [0.22, 1, 0.36, 1] })
    return () => controls.stop()
  }, [value, mv, reduced])
  return <motion.span className={cn('tabular', className)}>{text}</motion.span>
}

/** A thin progress bar whose fill glides; `active` adds a slow sheen while work is happening. */
export function Bar({
  value,
  active,
  className,
  tone = 'primary',
}: {
  value: number
  active?: boolean
  className?: string
  tone?: 'primary' | 'ok' | 'muted'
}) {
  const color = tone === 'ok' ? 'var(--ok)' : tone === 'muted' ? 'var(--faint)' : 'var(--primary)'
  return (
    <div className={cn('relative h-1 overflow-hidden rounded-full bg-foreground/8', className)} role="presentation">
      <motion.div
        className="absolute inset-y-0 left-0 overflow-hidden rounded-full"
        style={{ background: color }}
        initial={false}
        animate={{ width: `${Math.max(0, Math.min(100, value))}%` }}
        transition={{ type: 'spring', stiffness: 120, damping: 26 }}
      >
        {active && <div className="animate-sheen absolute inset-y-0 w-1/3 bg-gradient-to-r from-transparent via-white/35 to-transparent" />}
      </motion.div>
    </div>
  )
}

/** A small ring for the sidebar and lists. */
export function Ring({ value, size = 16, stroke = 2, className }: { value: number; size?: number; stroke?: number; className?: string }) {
  const r = (size - stroke) / 2
  const c = 2 * Math.PI * r
  return (
    <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} className={cn('-rotate-90 shrink-0', className)} aria-hidden>
      <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke="currentColor" strokeOpacity={0.15} strokeWidth={stroke} />
      <motion.circle
        cx={size / 2}
        cy={size / 2}
        r={r}
        fill="none"
        stroke="var(--primary)"
        strokeWidth={stroke}
        strokeLinecap="round"
        strokeDasharray={c}
        initial={false}
        animate={{ strokeDashoffset: c * (1 - Math.max(0, Math.min(100, value)) / 100) }}
        transition={{ type: 'spring', stiffness: 120, damping: 24 }}
      />
    </svg>
  )
}
