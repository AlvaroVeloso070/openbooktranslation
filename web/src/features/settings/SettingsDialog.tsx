/**
 * The settings window (⌘, or the gear in the sidebar): a list of panels on the left, the chosen
 * panel on the right. Each panel is its own component in `./panels/`; they load with the window's
 * first opening (`./SettingsPanel.tsx`, a chunk of its own).
 */
import { Boxes, Cpu, Info, Languages, Loader2, Palette, ShieldCheck, TabletSmartphone, Wrench } from 'lucide-react'
import { AnimatePresence, motion } from 'motion/react'
import { lazy, Suspense } from 'react'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { useT } from '@/i18n'
import { cn } from '@/lib/utils'
import { useUi, type SettingsSection } from '@/stores/ui'
const SettingsPanel = lazy(() => import('./SettingsPanel').then((m) => ({ default: m.SettingsPanel })))

// Translation, then Models (which model does each stage) come before Engines (setting them up).
const SECTIONS: { id: SettingsSection; icon: typeof Palette }[] = [
  { id: 'appearance', icon: Palette },
  { id: 'translation', icon: Languages },
  { id: 'models', icon: Boxes },
  { id: 'engines', icon: Cpu },
  { id: 'quality', icon: ShieldCheck },
  { id: 'ereaders', icon: TabletSmartphone },
  { id: 'advanced', icon: Wrench },
  { id: 'about', icon: Info },
]

export function SettingsDialog() {
  const t = useT()
  const d = t.settings.dialog
  const open = useUi((s) => s.settingsOpen)
  const section = useUi((s) => s.settingsSection)
  const set = useUi((s) => s.set)
  const current = SECTIONS.find((s) => s.id === section) ?? SECTIONS[0]

  return (
    <Dialog open={open} onOpenChange={(o) => set({ settingsOpen: o })}>
      <DialogContent className="flex h-[min(40rem,calc(100vh-4rem))] gap-0 overflow-hidden p-0 sm:max-w-[54rem]">
        <DialogTitle className="sr-only">{d.title}</DialogTitle>
        <DialogDescription className="sr-only">{d.description}</DialogDescription>
        <nav className="flex w-52 shrink-0 flex-col gap-px border-r border-border bg-sidebar p-3 pt-12 backdrop-blur-xl" aria-label={d.nav}>
          {SECTIONS.map((s) => {
            const Icon = s.icon
            const active = s.id === current.id
            return (
              <button
                key={s.id}
                type="button"
                aria-current={active ? 'page' : undefined}
                onClick={() => set({ settingsSection: s.id })}
                className={cn(
                  'relative flex min-h-8 items-center gap-2.5 rounded-md px-2 py-1 text-left text-[0.92rem] leading-tight outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring',
                  active ? 'text-foreground' : 'text-muted-foreground hover:text-foreground',
                )}
              >
                {active && (
                  <motion.span
                    layoutId="settings-active"
                    className="absolute inset-0 rounded-md bg-sidebar-accent"
                    transition={{ type: 'spring', stiffness: 500, damping: 40 }}
                  />
                )}
                <span
                  className={cn(
                    'relative grid size-5 shrink-0 place-items-center rounded-[5px]',
                    active ? 'bg-primary text-primary-foreground' : 'bg-foreground/[0.07] text-muted-foreground',
                  )}
                >
                  <Icon className="size-3" />
                </span>
                <span className="relative min-w-0">{d.sections[s.id]}</span>
              </button>
            )
          })}
        </nav>
        <div className="flex min-w-0 flex-1 flex-col">
          <header className="flex h-12 shrink-0 items-center border-b border-border px-6">
            <h2 className="text-[1rem] font-semibold">{d.sections[current.id]}</h2>
          </header>
          <div className="relative flex-1 overflow-y-auto">
            <AnimatePresence mode="wait" initial={false}>
              <motion.div
                key={current.id}
                initial={{ opacity: 0, x: 8 }}
                animate={{ opacity: 1, x: 0 }}
                exit={{ opacity: 0, x: -8 }}
                transition={{ duration: 0.16, ease: 'easeOut' }}
                className="space-y-7 px-6 py-6"
              >
                <Suspense
                  fallback={
                    <div className="grid place-items-center py-8 text-muted-foreground" role="status">
                      <Loader2 className="size-5 animate-spin" aria-label={d.loading} />
                    </div>
                  }
                >
                  <SettingsPanel section={current.id} />
                </Suspense>
              </motion.div>
            </AnimatePresence>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  )
}
