import { Check } from 'lucide-react'
import { motion } from 'motion/react'
import type { ReactNode } from 'react'
import { Link, useNavigate } from 'react-router'
import { bookPath } from '@/app/routes'
import { CoverArt } from '@/components/CoverArt'
import { Bar } from '@/components/Motion'
import { ContextMenu, ContextMenuContent, ContextMenuItem, ContextMenuSeparator, ContextMenuTrigger } from '@/components/ui/context-menu'
import { useT } from '@/i18n'
import type { LibraryBook } from '@/lib/api/types'
import { BOOK_FORMAT_LABEL, formatRelative, langCode } from '@/lib/format'
import { percent, percentLabel, STATUS_LABEL, type BookStatus } from '@/lib/progress'
import { shownAuthors, shownTitle } from '@/lib/bookTitle'
import { cn } from '@/lib/utils'
import { chaptersLabel, statusOf } from './libraryView'

interface CardProps {
  book: LibraryBook
  index: number
  /** Ask to delete the book (the page confirms first). */
  onDelete: (book: LibraryBook) => void
}

function BookMenu({ book, onDelete, children }: { book: LibraryBook; onDelete: (book: LibraryBook) => void; children: ReactNode }) {
  const navigate = useNavigate()
  const t = useT().library.card
  return (
    <ContextMenu>
      <ContextMenuTrigger asChild>{children}</ContextMenuTrigger>
      <ContextMenuContent className="w-48">
        <ContextMenuItem onSelect={() => navigate(bookPath(book.slug))}>{t.open}</ContextMenuItem>
        <ContextMenuItem onSelect={() => navigate(bookPath(book.slug, 'preview'))}>{t.preview}</ContextMenuItem>
        <ContextMenuItem onSelect={() => navigate(bookPath(book.slug, 'export'))}>{t.export}</ContextMenuItem>
        <ContextMenuSeparator />
        <ContextMenuItem variant="destructive" onSelect={() => onDelete(book)}>
          {t.delete}
        </ContextMenuItem>
      </ContextMenuContent>
    </ContextMenu>
  )
}

function StatusText({ book, status }: { book: LibraryBook; status: BookStatus }) {
  const t = useT().library.card
  return (
    <span
      className={cn(
        'flex items-center gap-1.5 tabular',
        status === 'translating' && 'text-primary',
        status === 'attention' && 'text-warn',
        status === 'done' && 'text-ok',
        (status === 'new' || status === 'paused') && 'text-muted-foreground',
      )}
    >
      {status === 'translating' && <span className="size-1.5 animate-pulse rounded-full bg-primary" />}
      {/* The card's link is named by its text: say the status where only a number shows. */}
      {(status === 'translating' || status === 'done' || status === 'attention') && <span className="sr-only">{STATUS_LABEL[status]}, </span>}
      {status === 'new'
        ? STATUS_LABEL.new
        : status === 'attention'
          ? t.failed(book.progress.failed)
          : status === 'paused'
            ? t.paused(percentLabel(book.progress))
            : percentLabel(book.progress)}
    </span>
  )
}

/** "EPUB · 12 chapters" (chapters only when the server reports them). */
function formatLine(book: LibraryBook): string {
  const chapters = chaptersLabel(book)
  return [BOOK_FORMAT_LABEL[book.source_format], chapters].filter(Boolean).join(' · ')
}

export function BookCard({ book, index, onDelete }: CardProps) {
  // Re-renders with the language: the format, status and chapter labels follow it.
  const t = useT()
  const status = statusOf(book)
  const pct = percent(book.progress)
  return (
    <BookMenu book={book} onDelete={onDelete}>
      <motion.div
        layout
        initial={{ opacity: 0, y: 14 }}
        animate={{ opacity: 1, y: 0, transition: { delay: Math.min(index, 12) * 0.035, duration: 0.45, ease: [0.22, 1, 0.36, 1] } }}
        exit={{ opacity: 0, scale: 0.96, transition: { duration: 0.15 } }}
        transition={{ type: 'spring', stiffness: 300, damping: 32 }}
        role="listitem"
      >
        <Link to={bookPath(book.slug)} className="group block rounded-lg outline-none">
          <div className="relative transition-transform duration-300 ease-out group-hover:-translate-y-1 group-focus-visible:-translate-y-1">
            <CoverArt
              slug={book.slug}
              title={shownTitle(book)}
              author={shownAuthors(book)[0]}
              url={book.cover_url}
              layoutId={`cover-${book.slug}`}
              className="w-full transition-shadow duration-300 group-hover:[box-shadow:var(--shadow-lift)] group-focus-visible:ring-2 group-focus-visible:ring-ring"
            />
            {pct > 0 && pct < 100 && (
              <div className="absolute inset-x-2 bottom-2 rounded-full bg-black/35 p-[2px] backdrop-blur-sm">
                <Bar value={pct} active={status === 'translating'} className="h-[3px] bg-white/15" />
              </div>
            )}
            {status === 'done' && (
              <span className="absolute right-1.5 top-1.5 grid size-5 place-items-center rounded-full bg-black/40 text-white/90 backdrop-blur-sm">
                <Check className="size-3" strokeWidth={2.5} />
              </span>
            )}
          </div>
          <div className="mt-3 px-0.5">
            <p className="line-clamp-2 font-book text-[0.98rem] leading-snug text-foreground/90">{shownTitle(book)}</p>
            <p className="mt-0.5 truncate text-[0.85rem] text-muted-foreground">{shownAuthors(book).join(', ') || t.library.card.unknownAuthor}</p>
            <p className="mt-1 truncate text-[0.78rem] text-faint">{formatLine(book)}</p>
            <div className="mt-1 flex items-center justify-between gap-2 text-[0.8rem]">
              <span className="text-faint">
                {langCode(book.source_language)} → {langCode(book.target_language)}
              </span>
              <StatusText book={book} status={status} />
            </div>
          </div>
        </Link>
      </motion.div>
    </BookMenu>
  )
}

export const LIST_COLUMNS = 'grid-cols-[2.25rem_minmax(0,2.4fr)_minmax(0,1fr)_6.5rem_minmax(7rem,1.2fr)_6.5rem]'

export function BookRow({ book, index, onDelete }: CardProps) {
  const t = useT()
  const status = statusOf(book)
  const pct = percent(book.progress)
  const chapters = chaptersLabel(book)
  return (
    <BookMenu book={book} onDelete={onDelete}>
      <motion.div
        layout
        initial={{ opacity: 0, y: 6 }}
        animate={{ opacity: 1, y: 0, transition: { delay: Math.min(index, 14) * 0.02 } }}
        exit={{ opacity: 0 }}
        transition={{ type: 'spring', stiffness: 400, damping: 36 }}
        role="listitem"
      >
        <Link
          to={bookPath(book.slug)}
          className={cn(
            'grid items-center gap-4 rounded-lg px-3 py-2 outline-none transition-colors hover:bg-foreground/[0.035] focus-visible:bg-foreground/[0.05] focus-visible:ring-2 focus-visible:ring-ring',
            LIST_COLUMNS,
          )}
        >
          <CoverArt
            slug={book.slug}
            title={shownTitle(book)}
            author={shownAuthors(book)[0]}
            url={book.cover_url}
            layoutId={`cover-${book.slug}`}
            className="w-9 rounded-[2px_3px_3px_2px]"
          />
          <div className="min-w-0">
            <p className="truncate font-book text-[0.98rem] text-foreground/90">{shownTitle(book)}</p>
            <p className="truncate text-[0.85rem] text-muted-foreground">{shownAuthors(book).join(', ') || t.library.card.unknownAuthor}</p>
          </div>
          <span className="truncate text-[0.85rem] text-muted-foreground">
            {langCode(book.source_language)} → {langCode(book.target_language)}
          </span>
          <span className="min-w-0 text-[0.85rem] text-faint">
            <span className="block truncate">{BOOK_FORMAT_LABEL[book.source_format]}</span>
            {chapters && <span className="block truncate text-[0.78rem]">{chapters}</span>}
          </span>
          <div className="flex items-center gap-3">
            <Bar value={pct} active={status === 'translating'} tone={status === 'done' ? 'ok' : 'primary'} className="flex-1" />
            <span className="flex w-28 justify-end text-[0.85rem]">
              <StatusText book={book} status={status} />
            </span>
          </div>
          <span className="text-right text-[0.85rem] text-faint">{formatRelative(book.updated_at)}</span>
        </Link>
      </motion.div>
    </BookMenu>
  )
}
