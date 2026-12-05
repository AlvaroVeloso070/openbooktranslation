import { BookOpen, Download, FilePlus2, Languages, Library, Moon, PenLine, Power, Settings, Sparkles, Sun } from 'lucide-react'
import type { ReactNode } from 'react'
import { useMatch, useNavigate } from 'react-router'
import { CoverArt } from '@/components/CoverArt'
import { requestQuit } from '@/features/system/quit'
import { Command, CommandDialog, CommandEmpty, CommandGroup, CommandInput, CommandItem, CommandList, CommandShortcut } from '@/components/ui/command'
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

  const run = (fn: () => void) => {
    set({ paletteOpen: false })
    fn()
  }

  return (
    <CommandDialog open={open} onOpenChange={(o) => set({ paletteOpen: o })} title="Search" description="Find a book or an action">
      <Command>
        <CommandInput placeholder="Find a book or an action…" />
        <CommandList>
          <CommandEmpty>Nothing matches. Try a title, an author or an action.</CommandEmpty>
          {current && (
            <CommandGroup heading={current.title}>
              {BOOK_SECTIONS.map((section) => (
                <CommandItem
                  key={section.id}
                  value={`${section.label} ${current.title}`}
                  onSelect={() => run(() => navigate(bookPath(current.slug, section.id)))}
                >
                  {SECTION_ICON[section.id]} {section.label}
                </CommandItem>
              ))}
            </CommandGroup>
          )}
          {books.length > 0 && (
            <CommandGroup heading="Books">
              {books.map((b) => (
                <CommandItem key={b.slug} value={`${b.title} ${b.authors.join(' ')} ${b.slug}`} onSelect={() => run(() => navigate(bookPath(b.slug)))}>
                  <CoverArt slug={b.slug} title={b.title} author={b.authors[0]} url={b.cover_url} className="w-4 rounded-[1px_2px_2px_1px]" />
                  <span className="truncate">{b.title}</span>
                  <span className="truncate text-muted-foreground">{b.authors[0]}</span>
                  <CommandShortcut className="tabular">{percentLabel(b.progress)}</CommandShortcut>
                </CommandItem>
              ))}
            </CommandGroup>
          )}
          <CommandGroup heading="Actions">
            <CommandItem onSelect={() => run(() => navigate('/'))}>
              <Library /> Go to the library
            </CommandItem>
            <CommandItem onSelect={() => run(pickBookFile)}>
              <FilePlus2 /> Add a book
            </CommandItem>
            <CommandItem onSelect={() => run(() => useUi.getState().openSettings())}>
              <Settings /> Open settings <CommandShortcut>{mod},</CommandShortcut>
            </CommandItem>
            <CommandItem
              value="Set up an engine assistant install sign in onboarding"
              onSelect={() => run(() => useUi.getState().set({ onboardingOpen: true }))}
            >
              <Sparkles /> Set up an engine…
            </CommandItem>
            <CommandItem onSelect={() => run(() => switchTheme(theme === 'dark' ? 'light' : 'dark'))}>
              {theme === 'dark' ? <Sun /> : <Moon />} Switch to the {theme === 'dark' ? 'Paper' : 'Graphite'} theme
            </CommandItem>
            <CommandItem value="Quit OpenBookTranslation stop exit close" onSelect={() => run(requestQuit)}>
              <Power /> Quit OpenBookTranslation
            </CommandItem>
          </CommandGroup>
        </CommandList>
      </Command>
    </CommandDialog>
  )
}
