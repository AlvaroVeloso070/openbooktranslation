import { ArrowDownUp, LayoutGrid, List, Plus, Search } from 'lucide-react'
import { AnimatePresence, motion } from 'motion/react'
import { useMemo, useState } from 'react'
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
import { Segmented } from '@/components/Segmented'
import { bookStatus, percent } from '@/lib/progress'
import { useLibrary } from '@/stores/library'
import { useUi } from '@/stores/ui'
import { BookCard, BookRow } from './BookCard'

type Filter = 'all' | 'progress' | 'done' | 'new'
type Sort = 'recent' | 'title' | 'progress'

export function LibraryPage() {
  const projects = useLibrary((s) => s.projects)
  const runs = useLibrary((s) => s.runs)
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState<Filter>('all')
  const [sort, setSort] = useState<Sort>('recent')
  const [view, setView] = useState<'grid' | 'list'>('grid')

  const visible = useMemo(() => {
    const q = query.trim().toLowerCase()
    const list = projects.filter((p) => {
      if (q && !`${p.title} ${p.authors.join(' ')}`.toLowerCase().includes(q)) return false
      const run = runs[p.slug]
      const status = bookStatus(
        p.progress,
        run ? { ...p.latest_job!, status: run.status === 'running' ? 'running' : run.status === 'paused' ? 'paused' : p.latest_job!.status } : p.latest_job,
      )
      if (filter === 'progress') return status === 'translating' || status === 'paused' || status === 'attention'
      if (filter === 'done') return status === 'done'
      if (filter === 'new') return status === 'new'
      return true
    })
    return [...list].sort((a, b) =>
      sort === 'title'
        ? a.title.localeCompare(b.title)
        : sort === 'progress'
          ? percent(b.progress) - percent(a.progress)
          : b.updated_at.localeCompare(a.updated_at),
    )
    // Re-sorting on every progress tick would shuffle cards under the pointer: sort by the
    // snapshot when the controls change, not on each update.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projects.length, query, filter, sort])

  const live = new Map(projects.map((p) => [p.slug, p]))

  return (
    <>
      <Toolbar title="Library" subtitle={`${projects.length} books`}>
        <div className="relative">
          <Search className="pointer-events-none absolute left-2 top-1/2 size-3.5 -translate-y-1/2 text-faint" />
          <input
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
          items={[
            { value: 'all', label: 'All' },
            { value: 'progress', label: 'In progress' },
            { value: 'done', label: 'Translated' },
            { value: 'new', label: 'Not started' },
          ]}
        />
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button variant="ghost" size="icon-sm" aria-label="Sort">
              <ArrowDownUp />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" className="w-44">
            <DropdownMenuLabel>Sort by</DropdownMenuLabel>
            <DropdownMenuRadioGroup value={sort} onValueChange={(v) => setSort(v as Sort)}>
              <DropdownMenuRadioItem value="recent">Recently opened</DropdownMenuRadioItem>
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
        <Button size="sm" className="ml-1" onClick={() => document.getElementById('add-book-input')?.click()}>
          <Plus /> Add book
        </Button>
        <input
          id="add-book-input"
          type="file"
          hidden
          accept=".epub,.pdf,.docx,.md,.markdown,.txt"
          onChange={(e) => {
            const f = e.target.files?.[0]
            if (f) useUi.getState().set({ importFile: { name: f.name, size: f.size } })
            e.target.value = ''
          }}
        />
      </Toolbar>

      <div className="flex-1 overflow-y-auto">
        {visible.length === 0 ? (
          <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="grid h-full place-items-center p-10 text-center">
            <div>
              <p className="font-book text-xl text-foreground/85">{query ? `No book matches “${query}”` : 'No books here yet'}</p>
              <p className="mt-1.5 text-muted-foreground">
                {query ? 'Search looks at titles and authors.' : 'Drop an EPUB, PDF, Word, Markdown or text file anywhere in this window to add it.'}
              </p>
            </div>
          </motion.div>
        ) : view === 'grid' ? (
          <div className="grid grid-cols-[repeat(auto-fill,minmax(9.5rem,1fr))] gap-x-7 gap-y-9 px-8 pb-16 pt-7">
            <AnimatePresence mode="popLayout">
              {visible.map((p, i) => (
                <BookCard key={p.slug} p={live.get(p.slug) ?? p} index={i} />
              ))}
            </AnimatePresence>
          </div>
        ) : (
          <div className="px-5 pb-16 pt-3">
            <div className="grid grid-cols-[2.25rem_minmax(0,2.4fr)_minmax(0,1fr)_5.5rem_minmax(7rem,1.2fr)_6.5rem] gap-4 px-3 pb-2 text-[0.8rem] text-faint">
              <span />
              <span>Title</span>
              <span>Languages</span>
              <span>Format</span>
              <span>Translated</span>
              <span className="text-right">Opened</span>
            </div>
            <AnimatePresence mode="popLayout">
              {visible.map((p, i) => (
                <BookRow key={p.slug} p={live.get(p.slug) ?? p} index={i} />
              ))}
            </AnimatePresence>
          </div>
        )}
      </div>
    </>
  )
}
