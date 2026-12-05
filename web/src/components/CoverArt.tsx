/**
 * A book cover: the real one when the book has it, otherwise one set in type from the title and
 * author. The generated covers pick a palette and one of four layouts from the slug, so a book
 * always looks the same. Sizes use container units, so one cover works at 40 px and at 280 px.
 */
import { motion } from 'motion/react'
import { useState, type CSSProperties } from 'react'
import { cn } from '@/lib/utils'
import { seeded } from '@/lib/seeded'

const PALETTES: [bg: string, deep: string][] = [
  ['#5d4a5f', '#46374a'], // plum
  ['#4c5e57', '#3a4943'], // sage
  ['#6e5243', '#563f33'], // umber
  ['#45536a', '#344053'], // slate
  ['#84693c', '#69522d'], // ochre
  ['#55603f', '#424b30'], // moss
  ['#7a4e52', '#5f3c3f'], // rosewood
  ['#3d4352', '#2d323e'], // ink
]
const INK = '#eee6d8'

interface Props {
  slug: string
  title: string
  author?: string
  url?: string | null
  className?: string
  /** Shared-element id, so the cover glides between the library and the book. */
  layoutId?: string
  style?: CSSProperties
}

export function CoverArt({ slug, title, author, url, className, layoutId, style }: Props) {
  // A cover that fails to load (the server answers 404 when a book has none) falls back to the
  // generated one. Remember which URL failed, so a new URL is tried again.
  const [failed, setFailed] = useState<string | null>(null)
  const showImage = !!url && failed !== url
  return (
    <motion.div
      layoutId={layoutId}
      transition={{ type: 'spring', stiffness: 260, damping: 32 }}
      className={cn('relative aspect-[2/3] overflow-hidden rounded-[3px_6px_6px_3px] bg-muted [container-type:inline-size]', className)}
      style={{ boxShadow: 'var(--shadow-soft)', ...style }}
      data-cover={showImage ? 'image' : 'generated'}
    >
      {showImage ? (
        <img src={url} alt="" className="absolute inset-0 size-full object-cover" draggable={false} onError={() => setFailed(url)} />
      ) : (
        // Decorative: the title and author are always written next to the cover.
        <Generated slug={slug} title={title} author={author} />
      )}
      {/* The binding: a soft crease near the left edge. */}
      <div
        aria-hidden
        className="pointer-events-none absolute inset-0"
        style={{
          background:
            'linear-gradient(90deg, rgb(0 0 0 / .28) 0%, rgb(255 255 255 / .10) 2.2%, rgb(0 0 0 / .10) 4.5%, transparent 9%), linear-gradient(180deg, rgb(255 255 255 / .06), transparent 30%, rgb(0 0 0 / .08))',
        }}
      />
    </motion.div>
  )
}

function Generated(props: { slug: string; title: string; author?: string }) {
  return (
    <div aria-hidden className="contents">
      <GeneratedArt {...props} />
    </div>
  )
}

function GeneratedArt({ slug, title, author }: { slug: string; title: string; author?: string }) {
  const rand = seeded(slug)
  const [bg, deep] = PALETTES[Math.floor(rand() * PALETTES.length)]
  const layout = Math.floor(rand() * 4)
  const main = title.split(/[:;]/)[0].trim()
  const long = main.length > 22
  const longestWord = Math.max(...main.split(/\s+/).map((w) => w.length))
  /** Title size in cqw: the layout's size, shrunk so the longest word fits `avail` cqw. */
  const fit = (size: number, avail: number) => `${Math.min(size, avail / (longestWord * 0.56)).toFixed(2)}cqw`
  const base: CSSProperties = { background: bg, color: INK }

  if (layout === 0)
    return (
      <div className="absolute inset-0 flex flex-col items-center justify-between px-[11cqw] py-[14cqw] text-center font-book" style={base}>
        <div aria-hidden className="absolute inset-[5.5cqw] border opacity-45" style={{ borderColor: INK }} />
        <div aria-hidden className="absolute inset-[7.5cqw] border opacity-20" style={{ borderColor: INK }} />
        <span className="mt-[16cqw] text-balance italic leading-[1.08]" style={{ fontSize: fit(long ? 10 : 13, 76) }}>
          {main}
        </span>
        <span className="text-[6.2cqw] tracking-[0.06em] opacity-80 [font-variant-caps:all-small-caps]">{author}</span>
      </div>
    )

  if (layout === 1)
    return (
      <div className="absolute inset-0 overflow-hidden font-book" style={base}>
        <span aria-hidden className="absolute -right-[12cqw] -top-[22cqw] leading-none opacity-[0.13]" style={{ fontSize: '125cqw' }}>
          {main[0]}
        </span>
        <span className="absolute left-[9cqw] top-[9cqw] text-[6cqw] opacity-75">{author}</span>
        <span
          className="absolute inset-x-[9cqw] bottom-[11cqw] text-balance leading-[1.02] tracking-[-0.01em]"
          style={{ fontSize: fit(long ? 11 : 15, 82), fontWeight: 500 }}
        >
          {main}
        </span>
      </div>
    )

  if (layout === 2)
    return (
      <div className="absolute inset-0 overflow-hidden font-book" style={base}>
        <div className="absolute inset-x-0 bottom-0 h-[42%]" style={{ background: deep }} />
        <div
          aria-hidden
          className="absolute left-1/2 top-[58%] size-[46cqw] -translate-x-1/2 -translate-y-1/2 rounded-full"
          style={{ background: INK, opacity: 0.16 }}
        />
        <span className="absolute inset-x-[10cqw] top-[13cqw] text-balance text-center leading-[1.08]" style={{ fontSize: fit(long ? 10 : 12.5, 78) }}>
          {main}
        </span>
        <span className="absolute inset-x-0 bottom-[10cqw] text-center text-[6cqw] italic opacity-80">{author}</span>
      </div>
    )

  return (
    <div className="absolute inset-0 overflow-hidden font-book" style={base}>
      <div className="absolute inset-y-0 left-0 w-[19%]" style={{ background: deep }} />
      <div aria-hidden className="absolute inset-y-0 left-[19%] w-px opacity-30" style={{ background: INK }} />
      <span
        className="absolute left-[28cqw] right-[8cqw] top-[14cqw] text-balance leading-[1.06]"
        style={{ fontSize: fit(long ? 10 : 12.5, 62), fontWeight: 500 }}
      >
        {main}
      </span>
      <span className="absolute bottom-[10cqw] left-[28cqw] right-[8cqw] text-[6cqw] opacity-75">{author}</span>
    </div>
  )
}
