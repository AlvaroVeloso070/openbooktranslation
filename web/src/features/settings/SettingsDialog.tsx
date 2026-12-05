/**
 * The settings window (⌘, or the gear in the sidebar): a list of panels on the left, the chosen
 * panel on the right. Each panel is its own component in `./panels/`.
 */
import { Cpu, Info, Languages, Palette, ShieldCheck, TabletSmartphone, Wrench } from 'lucide-react'
import { AnimatePresence, motion } from 'motion/react'
import type { ComponentType } from 'react'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { cn } from '@/lib/utils'
import { useUi, type SettingsSection } from '@/stores/ui'
import { AboutPanel } from './panels/AboutPanel'
import { AdvancedPanel } from './panels/AdvancedPanel'
import { AppearancePanel } from './panels/AppearancePanel'
import { EnginesPanel } from './panels/EnginesPanel'
import { EreadersPanel } from './panels/EreadersPanel'
import { QualityPanel } from './panels/QualityPanel'
import { TranslationPanel } from './panels/TranslationPanel'

const SECTIONS: { id: SettingsSection; label: string; icon: typeof Palette; Panel: ComponentType }[] = [
  { id: 'appearance', label: 'Appearance', icon: Palette, Panel: AppearancePanel },
  { id: 'engines', label: 'Engines', icon: Cpu, Panel: EnginesPanel },
  { id: 'translation', label: 'Translation', icon: Languages, Panel: TranslationPanel },
  { id: 'quality', label: 'Quality checks', icon: ShieldCheck, Panel: QualityPanel },
  { id: 'ereaders', label: 'E-readers', icon: TabletSmartphone, Panel: EreadersPanel },
  { id: 'advanced', label: 'Advanced', icon: Wrench, Panel: AdvancedPanel },
  { id: 'about', label: 'About', icon: Info, Panel: AboutPanel },
]

export function SettingsDialog() {
  const open = useUi((s) => s.settingsOpen)
  const section = useUi((s) => s.settingsSection)
  const set = useUi((s) => s.set)
  const current = SECTIONS.find((s) => s.id === section) ?? SECTIONS[0]
  const Panel = current.Panel

  return (
    <Dialog open={open} onOpenChange={(o) => set({ settingsOpen: o })}>
      <DialogContent className="flex h-[min(40rem,calc(100vh-4rem))] gap-0 overflow-hidden p-0 sm:max-w-[54rem]">
        <DialogTitle className="sr-only">Settings</DialogTitle>
        <DialogDescription className="sr-only">Appearance, engines and defaults for new books</DialogDescription>
        <nav className="flex w-52 shrink-0 flex-col gap-px border-r border-border bg-sidebar p-3 pt-12 backdrop-blur-xl" aria-label="Settings sections">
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
                  'relative flex h-8 items-center gap-2.5 rounded-md px-2 text-[0.92rem] outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring',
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
                    'relative grid size-5 place-items-center rounded-[5px]',
                    active ? 'bg-primary text-primary-foreground' : 'bg-foreground/[0.07] text-muted-foreground',
                  )}
                >
                  <Icon className="size-3" />
                </span>
                <span className="relative">{s.label}</span>
              </button>
            )
          })}
        </nav>
        <div className="flex min-w-0 flex-1 flex-col">
          <header className="flex h-12 shrink-0 items-center border-b border-border px-6">
            <h2 className="text-[1rem] font-semibold">{current.label}</h2>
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
                <Panel />
              </motion.div>
            </AnimatePresence>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  )
}
