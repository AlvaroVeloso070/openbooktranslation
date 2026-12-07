import { BookOpen, Download, FilePlus2, Languages, Library, Moon, PenLine, Power, Settings, Sparkles, Sun } from 'lucide-react'
import type { ReactNode } from 'react'
import { useMatch, useNavigate } from 'react-router'
import { CoverArt } from '@/components/CoverArt'
import { requestQuit } from '@/features/system/quit'
import { useT } from '@/i18n'
import { Command, CommandDialog, CommandEmpty, CommandGroup, CommandInput, CommandItem, CommandList, CommandShortcut } from '@/components/ui/command'
import { shownAuthors, shownTitle, titleHaystack } from '@/lib/bookTitle'
import { percentLabel } from '@/lib/progress'
import { switchTheme, useResolvedTheme } from '@/lib/theme'
import { useLibrary, useLibraryBook } from '@/stores/library'
import { pickBookFile, useUi } from '@/stores/ui'
import { bookPath, BOOK_SECTIONS, type BookSection } from './routes'
import { modKey } from './shortcuts'

const SECTION_ICON: Record<BookSection, ReactNode> = {
  translate: <Languages />,
  review: <PenLine />,
  preview: <BookOpen />,
  export: <Download />,
}

/** ⌘K: jump to a book or one of its screens, or run an action. */
export function CommandPalette() {
  const open = useUi((s) => s.paletteOpen)
  const set = useUi((s) => s.set)
  const books = useLibrary((s) => s.books)
  const slug = useMatch('/books/:slug/*')?.params.slug
  const current = useLibraryBook(slug)
  const navigate = useNavigate()
  const theme = useResolvedTheme()
  const mod = modKey()
  const t = useT()
  const p = t.shell.palette

  const run = (fn: () => void) => {
    set({ paletteOpen: false })
    fn()
  }

  return (
    <CommandDialog open={open} onOpenChange={(o) => set({ paletteOpen: o })} title={p.title} description={p.description}>
      <Command>
        <CommandInput placeholder={p.placeholder} />
        <CommandList>
          <CommandEmpty>{p.empty}</CommandEmpty>
          {current && (
            <CommandGroup heading={current.title}>
              {BOOK_SECTIONS.map((section) => (
                <CommandItem
                  key={section.id}
                  value={`${t.shell.sections[section.id]} ${current.title}`}
                  onSelect={() => run(() => navigate(bookPath(current.slug, section.id)))}
                >
                  {SECTION_ICON[section.id]} {t.shell.sections[section.id]}
                </CommandItem>
              ))}
            </CommandGroup>
          )}
          {books.length > 0 && (
            <CommandGroup heading={p.books}>
              {books.map((b) => (
                <CommandItem key={b.slug} value={`${titleHaystack(b)} ${b.slug}`} onSelect={() => run(() => navigate(bookPath(b.slug)))}>
                  <CoverArt slug={b.slug} title={shownTitle(b)} author={shownAuthors(b)[0]} url={b.cover_url} className="w-4 rounded-[1px_2px_2px_1px]" />
                  <span className="truncate">{shownTitle(b)}</span>
                  <span className="truncate text-muted-foreground">{shownAuthors(b)[0]}</span>
                  <CommandShortcut className="tabular">{percentLabel(b.progress)}</CommandShortcut>
                </CommandItem>
              ))}
            </CommandGroup>
          )}
          <CommandGroup heading={p.actions}>
            <CommandItem onSelect={() => run(() => navigate('/'))}>
              <Library /> {p.goToLibrary}
            </CommandItem>
            <CommandItem onSelect={() => run(pickBookFile)}>
              <FilePlus2 /> {p.addBook}
            </CommandItem>
            <CommandItem onSelect={() => run(() => useUi.getState().openSettings())}>
              <Settings /> {p.openSettings} <CommandShortcut>{mod},</CommandShortcut>
            </CommandItem>
            <CommandItem value={p.setUpEngineKeywords} onSelect={() => run(() => useUi.getState().set({ onboardingOpen: true }))}>
              <Sparkles /> {p.setUpEngine}
            </CommandItem>
            <CommandItem onSelect={() => run(() => switchTheme(theme === 'dark' ? 'light' : 'dark'))}>
              {theme === 'dark' ? <Sun /> : <Moon />} {theme === 'dark' ? p.toPaper : p.toGraphite}
            </CommandItem>
            <CommandItem value={p.quitKeywords} onSelect={() => run(requestQuit)}>
              <Power /> {p.quit}
            </CommandItem>
          </CommandGroup>
        </CommandList>
      </Command>
    </CommandDialog>
  )
}
