import { ArrowDownUp, LayoutGrid, List, Loader2, Plus, RotateCw, Search } from 'lucide-react'
import { AnimatePresence, motion } from 'motion/react'
import { useEffect, useMemo, useState } from 'react'
import { Segmented } from '@/components/Segmented'
import { Toolbar } from '@/components/Toolbar'
import { Button } from '@/components/ui/button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import type { LibraryBook } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { useLibrary } from '@/stores/library'
import { pickBookFile } from '@/stores/ui'
import { BookCard, BookRow, LIST_COLUMNS } from './BookCard'
import { DeleteBookDialog } from './DeleteBookDialog'
import { activeBooks, FILTER_LABEL, visibleBooks, type LibraryFilter, type LibrarySort } from './libraryView'

/** How often the library refreshes while a book is being translated (progress on the cards). */
export const LIVE_REFRESH_MS = 5000

const VIEW_KEY = 'obt.library.view'

function savedView(): 'grid' | 'list' {
  try {
    return localStorage.getItem(VIEW_KEY) === 'list' ? 'list' : 'grid'
  } catch {
    return 'grid'
  }
}

export function LibraryPage() {
  const books = useLibrary((s) => s.books)
  const status = useLibrary((s) => s.status)
  const error = useLibrary((s) => s.error)
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState<LibraryFilter>('all')
  const [sort, setSort] = useState<LibrarySort>('recent')
  const [view, setViewState] = useState<'grid' | 'list'>(savedView)
  const [deleting, setDeleting] = useState<LibraryBook | null>(null)

  const setView = (next: 'grid' | 'list') => {
    setViewState(next)
    try {
      localStorage.setItem(VIEW_KEY, next)
    } catch {
      // The choice then lasts for the page only.
    }
  }

  useEffect(() => {
    void useLibrary.getState().load()
  }, [])

  // Keep the progress on the cards current while something is being translated.
  const live = activeBooks(books).some((b) => b.latest_job?.status === 'running')
  useEffect(() => {
    if (!live) return
    const id = window.setInterval(() => void useLibrary.getState().load(), LIVE_REFRESH_MS)
    return () => window.clearInterval(id)
  }, [live])

  const visible = useMemo(() => visibleBooks(books, { query, filter, sort }), [books, query, filter, sort])
  const loading = status === 'idle' || (status === 'loading' && books.length === 0)

  return (
    <>
      <Toolbar title="Library" subtitle={status === 'ready' ? `${books.length} ${books.length === 1 ? 'book' : 'books'}` : undefined}>
        <div className="relative">
          <Search className="pointer-events-none absolute left-2 top-1/2 size-3.5 -translate-y-1/2 text-faint" />
          <input
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search titles and authors"
            aria-label="Search titles and authors"
            className="h-7 w-56 rounded-md border border-input bg-foreground/[0.03] pl-7 pr-2 text-[0.9rem] outline-none transition-[width,border-color] duration-300 placeholder:text-faint focus:w-72 focus:border-ring"
          />
        </div>
        <Segmented
          aria-label="Show"
          value={filter}
          onValueChange={setFilter}
          items={(Object.keys(FILTER_LABEL) as LibraryFilter[]).map((value) => ({ value, label: FILTER_LABEL[value] }))}
        />
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button variant="ghost" size="icon-sm" aria-label="Sort">
              <ArrowDownUp />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" className="w-44">
            <DropdownMenuLabel>Sort by</DropdownMenuLabel>
            <DropdownMenuRadioGroup value={sort} onValueChange={(v) => setSort(v as LibrarySort)}>
              <DropdownMenuRadioItem value="recent">Recently changed</DropdownMenuRadioItem>
              <DropdownMenuRadioItem value="title">Title</DropdownMenuRadioItem>
              <DropdownMenuRadioItem value="progress">Progress</DropdownMenuRadioItem>
            </DropdownMenuRadioGroup>
          </DropdownMenuContent>
        </DropdownMenu>
        <Segmented
          aria-label="View"
          value={view}
          onValueChange={setView}
          items={[
            { value: 'grid', label: <LayoutGrid />, ariaLabel: 'Covers' },
            { value: 'list', label: <List />, ariaLabel: 'List' },
          ]}
        />
        <Button size="sm" className="ml-1" onClick={pickBookFile}>
          <Plus /> Add book
        </Button>
      </Toolbar>

      <div className="flex-1 overflow-y-auto">
        {loading ? (
          <div className="grid h-full place-items-center text-muted-foreground" role="status">
            <Loader2 className="size-5 animate-spin" aria-label="Loading the library" />
          </div>
        ) : status === 'error' && books.length === 0 ? (
          <Empty title="The library could not be loaded" text={error?.message ?? ''}>
            <Button variant="outline" size="sm" className="mt-4" onClick={() => void useLibrary.getState().load()}>
              <RotateCw /> Try again
            </Button>
          </Empty>
        ) : books.length === 0 ? (
          <Empty title="No books here yet" text="Drop an EPUB, PDF, Word, Markdown or text file anywhere in this window to add it.">
            <Button size="sm" className="mt-4" onClick={pickBookFile}>
              <Plus /> Add book
            </Button>
          </Empty>
        ) : visible.length === 0 ? (
          <Empty
            title={query ? `No book matches “${query}”` : `No books are ${FILTER_LABEL[filter].toLowerCase()}`}
            text={query ? 'Search looks at titles, authors and file names.' : 'Choose “All” to see every book.'}
          />
        ) : view === 'grid' ? (
          <div className="grid grid-cols-[repeat(auto-fill,minmax(9.5rem,1fr))] gap-x-7 gap-y-9 px-8 pb-16 pt-7" role="list" aria-label="Books">
            <AnimatePresence mode="popLayout">
              {visible.map((b, i) => (
                <BookCard key={b.slug} book={b} index={i} onDelete={setDeleting} />
              ))}
            </AnimatePresence>
          </div>
        ) : (
          <div className="px-5 pb-16 pt-3">
            <div className={cn('grid gap-4 px-3 pb-2 text-[0.8rem] text-faint', LIST_COLUMNS)} aria-hidden>
              <span />
              <span>Title</span>
              <span>Languages</span>
              <span>Format</span>
              <span>Translated</span>
              <span className="text-right">Changed</span>
            </div>
            <div role="list" aria-label="Books">
              <AnimatePresence mode="popLayout">
                {visible.map((b, i) => (
                  <BookRow key={b.slug} book={b} index={i} onDelete={setDeleting} />
                ))}
              </AnimatePresence>
            </div>
          </div>
        )}
      </div>
      <DeleteBookDialog book={deleting} onClose={() => setDeleting(null)} />
    </>
  )
}

function Empty({ title, text, children }: { title: string; text: string; children?: React.ReactNode }) {
  return (
    <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="grid h-full place-items-center p-10 text-center">
      <div>
        <p className="font-book text-xl text-foreground/85">{title}</p>
        <p className="mt-1.5 text-muted-foreground">{text}</p>
        {children}
      </div>
    </motion.div>
  )
}
