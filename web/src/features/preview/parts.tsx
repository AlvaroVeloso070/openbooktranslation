/** Pieces of the reader: the paper behind a two-page spread, page-turn zones, the progress bar and the text settings. */
import { ChevronLeft, ChevronRight, Type } from 'lucide-react'
import { motion } from 'motion/react'
import { useLayoutEffect, useState, type RefObject } from 'react'
import { Segmented } from '@/components/Segmented'
import { Button } from '@/components/ui/button'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Slider } from '@/components/ui/slider'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { useT } from '@/i18n'
import type { TocEntry } from '@/lib/foliate'
import { cn } from '@/lib/utils'
import type { ReaderPrefs } from '@/stores/reader'
import { MARGINS, measure, type ReaderLook } from './look'

/**
 * Two sheets of paper behind a two-page spread, so a chapter that ends on the left page reads as a
 * blank right page rather than as text pushed to one side. The geometry follows foliate's
 * paginator: a centred box of `min(2 × measure, width − gap)` split in two.
 */
export function PageSpread({ stage, look }: { stage: RefObject<HTMLDivElement | null>; look: ReaderLook }) {
  const [size, setSize] = useState<{ width: number; height: number } | null>(null)
  useLayoutEffect(() => {
    const el = stage.current
    if (!el) return
    const observer = new ResizeObserver(([entry]) => setSize({ width: entry.contentRect.width, height: entry.contentRect.height }))
    observer.observe(el)
    return () => observer.disconnect()
  }, [stage])
  if (!size) return null
  const gap = 0.06 * size.width
  const box = Math.min(2 * measure(look.fontSize), size.width - gap)
  // The paginator falls back to one page when two would not fit, or in a portrait window.
  if (box < measure(look.fontSize) * 1.5 || size.height > size.width) return null
  const margin = MARGINS[look.margin]
  const inset = Math.max(14, margin * 0.55)
  const dark = look.scheme === 'dark'
  const paper = dark ? `color-mix(in oklch, ${look.colors.bg}, white 3.5%)` : `color-mix(in oklch, ${look.colors.bg}, #fffdf8 70%)`
  const edge = dark ? 'rgb(0 0 0 / 0.35)' : 'rgb(60 50 30 / 0.12)'
  const gutter = dark ? 'rgb(0 0 0 / 0.22)' : 'rgb(60 50 30 / 0.08)'
  return (
    <motion.div
      aria-hidden
      data-testid="page-spread"
      initial={{ opacity: 0, scale: 0.985 }}
      animate={{ opacity: 1, scale: 1 }}
      exit={{ opacity: 0, scale: 0.985 }}
      transition={{ duration: 0.3, ease: [0.22, 1, 0.36, 1] }}
      className="pointer-events-none absolute flex"
      style={{ left: '50%', marginLeft: -box / 2 - 12, width: box + 24, top: margin - inset, bottom: margin - inset }}
    >
      {[0, 1].map((side) => (
        <div
          key={side}
          className="flex-1"
          style={{
            // A soft shadow along the fold.
            background: `linear-gradient(to ${side === 0 ? 'left' : 'right'}, ${gutter}, transparent 28px), ${paper}`,
            borderRadius: side === 0 ? '6px 2px 2px 6px' : '2px 6px 6px 2px',
            boxShadow: `0 1px 2px ${edge}, 0 14px 40px -18px ${edge}`,
          }}
        />
      ))}
    </motion.div>
  )
}

export function PageZone({ side, onClick }: { side: 'left' | 'right'; onClick: () => void }) {
  const l = useT().preview.look
  return (
    <button
      type="button"
      onClick={onClick}
      aria-label={side === 'left' ? l.previousPage : l.nextPage}
      className={cn(
        'group absolute inset-y-0 z-10 flex w-[9%] items-center outline-none',
        side === 'left' ? 'left-0 justify-start pl-3' : 'right-0 justify-end pr-3',
      )}
    >
      <span className="grid size-9 place-items-center rounded-full text-muted-foreground opacity-0 transition-opacity duration-300 group-hover:bg-foreground/5 group-hover:opacity-100 group-focus-visible:opacity-100">
        {side === 'left' ? <ChevronLeft className="size-5" /> : <ChevronRight className="size-5" />}
      </span>
    </button>
  )
}

export function ProgressScrubber({
  value,
  toc,
  onScrub,
  onCommit,
}: {
  value: number
  toc: TocEntry[]
  onScrub: (f: number) => void
  onCommit: (f: number) => void
}) {
  const l = useT().preview.look
  return (
    <div className="relative">
      <Slider
        aria-label={l.position}
        min={0}
        max={1000}
        step={1}
        value={[Math.round(value * 1000)]}
        onValueChange={([v]) => onScrub(v / 1000)}
        onValueCommit={([v]) => onCommit(v / 1000)}
        className="[&_[data-slot=slider-track]]:h-[3px]"
      />
      {/* Chapter marks on the track. */}
      <div className="pointer-events-none absolute inset-x-0 top-1/2 -translate-y-1/2" aria-hidden>
        {toc
          .filter((t) => t.depth === 0 && t.fraction > 0.001)
          .map((t) => (
            <span
              key={t.href}
              data-chapter-mark
              className="absolute top-1/2 h-2 w-px -translate-y-1/2 bg-foreground/25"
              style={{ left: `${t.fraction * 100}%` }}
            />
          ))}
      </div>
    </div>
  )
}

export function LookPopover({ prefs, onChange }: { prefs: ReaderPrefs; onChange: (patch: Partial<ReaderPrefs>) => void }) {
  const l = useT().preview.look
  return (
    <Popover>
      <Tooltip>
        <TooltipTrigger asChild>
          <PopoverTrigger asChild>
            <Button variant="ghost" size="icon-sm" aria-label={l.textAndLayout}>
              <Type />
            </Button>
          </PopoverTrigger>
        </TooltipTrigger>
        <TooltipContent>{l.textAndLayout}</TooltipContent>
      </Tooltip>
      <PopoverContent align="end" className="w-72 space-y-4">
        <div className="space-y-2">
          <div className="flex items-baseline justify-between text-sm">
            <span>{l.textSize}</span>
            <span className="text-muted-foreground tabular">{prefs.fontSize}%</span>
          </div>
          <div className="flex items-center gap-3">
            <span className="font-book text-xs">A</span>
            <Slider aria-label={l.textSize} min={70} max={180} step={5} value={[prefs.fontSize]} onValueChange={([v]) => onChange({ fontSize: v })} />
            <span className="font-book text-lg">A</span>
          </div>
        </div>
        <div className="space-y-2">
          <span className="text-sm">{l.typeface}</span>
          <Segmented
            fill
            aria-label={l.typeface}
            value={prefs.typeface}
            onValueChange={(typeface) => onChange({ typeface })}
            items={[
              { value: 'publisher', label: l.publisher },
              { value: 'serif', label: <span className="font-book">Literata</span>, ariaLabel: 'Literata' },
              { value: 'sans', label: l.sans },
            ]}
          />
        </div>
        <div className="space-y-2">
          <div className="flex items-baseline justify-between text-sm">
            <span>{l.lineSpacing}</span>
            <span className="text-muted-foreground tabular">{prefs.lineHeight.toFixed(1)}</span>
          </div>
          <Slider
            aria-label={l.lineSpacing}
            min={1.2}
            max={2.2}
            step={0.1}
            value={[prefs.lineHeight]}
            onValueChange={([v]) => onChange({ lineHeight: Math.round(v * 10) / 10 })}
          />
        </div>
        <div className="space-y-2">
          <span className="text-sm">{l.margins}</span>
          <Segmented
            fill
            aria-label={l.margins}
            value={prefs.margin}
            onValueChange={(margin) => onChange({ margin })}
            items={[
              { value: 'narrow', label: l.narrow },
              { value: 'normal', label: l.normal },
              { value: 'wide', label: l.wide },
            ]}
          />
        </div>
      </PopoverContent>
    </Popover>
  )
}
