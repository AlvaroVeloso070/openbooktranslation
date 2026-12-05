import { BookOpen, Download, FilePlus2, Moon, Settings, Sun } from 'lucide-react'
import { useNavigate } from 'react-router'
import { CoverArt } from '@/components/CoverArt'
import { Command, CommandDialog, CommandEmpty, CommandGroup, CommandInput, CommandItem, CommandList, CommandShortcut } from '@/components/ui/command'
import { percentLabel } from '@/lib/progress'
import { switchTheme, useResolvedTheme } from '@/lib/theme'
import { useLibrary } from '@/stores/library'
import { useUi } from '@/stores/ui'

export function CommandPalette() {
  const open = useUi((s) => s.paletteOpen)
  const set = useUi((s) => s.set)
  const projects = useLibrary((s) => s.projects)
  const navigate = useNavigate()
  const theme = useResolvedTheme()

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
          <CommandGroup heading="Books">
            {projects.map((p) => (
              <CommandItem key={p.slug} value={`${p.title} ${p.authors.join(' ')}`} onSelect={() => run(() => navigate(`/books/${p.slug}`))}>
                <CoverArt slug={p.slug} title={p.title} author={p.authors[0]} url={p.cover_url} className="w-4 rounded-[1px_2px_2px_1px]" />
                <span className="truncate">{p.title}</span>
                <span className="truncate text-muted-foreground">{p.authors[0]}</span>
                <CommandShortcut className="tabular">{percentLabel(p.progress)}</CommandShortcut>
              </CommandItem>
            ))}
          </CommandGroup>
          <CommandGroup heading="Actions">
            <CommandItem onSelect={() => run(() => document.getElementById('add-book-input')?.click())}>
              <FilePlus2 /> Add a book
            </CommandItem>
            <CommandItem onSelect={() => run(() => useUi.getState().openSettings())}>
              <Settings /> Open settings <CommandShortcut>⌘,</CommandShortcut>
            </CommandItem>
            <CommandItem onSelect={() => run(() => switchTheme(theme === 'dark' ? 'light' : 'dark'))}>
              {theme === 'dark' ? <Sun /> : <Moon />} Switch to {theme === 'dark' ? 'light' : 'dark'} theme
            </CommandItem>
            <CommandItem onSelect={() => run(() => navigate('/books/fables-retold/preview'))}>
              <BookOpen /> Preview “Fables Retold”
            </CommandItem>
            <CommandItem onSelect={() => run(() => navigate('/books/fables-retold/export'))}>
              <Download /> Export “Fables Retold”
            </CommandItem>
          </CommandGroup>
        </CommandList>
      </Command>
    </CommandDialog>
  )
}
