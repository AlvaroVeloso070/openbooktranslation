import { AnimatePresence, MotionConfig, motion } from 'motion/react'
import { useEffect, useState } from 'react'
import { useLocation, useOutlet } from 'react-router'
import { Toaster } from '@/components/ui/sonner'
import { TooltipProvider } from '@/components/ui/tooltip'
import { ImportSheet } from '@/features/library/ImportSheet'
import { Onboarding } from '@/features/onboarding/Onboarding'
import { SettingsDialog } from '@/features/settings/SettingsDialog'
import { useCloseGuard } from '@/features/system/closeGuard'
import { QuitDialog, StoppedScreen } from '@/features/system/QuitDialog'
import { useUpdateNotice } from '@/features/system/updateNotice'
import { useApplyLocale, useT } from '@/i18n'
import { useApplyTheme, useResolvedTheme } from '@/lib/theme'
import { useAppearance } from '@/stores/appearance'
import { useLibrary } from '@/stores/library'
import { useServer } from '@/stores/server'
import { ADD_BOOK_INPUT_ID, useUi } from '@/stores/ui'
import { CommandPalette } from './CommandPalette'
import { BOOK_ACCEPT, matchShortcut } from './shortcuts'
import { Sidebar } from './Sidebar'

/** Route content fades and settles in; the old page leaves quickly so nothing waits on it. */
function AnimatedOutlet() {
  const location = useLocation()
  const outlet = useOutlet()
  return (
    <AnimatePresence mode="popLayout" initial={false}>
      <motion.div
        key={location.pathname}
        className="absolute inset-0 flex flex-col"
        initial={{ opacity: 0, y: 6, filter: 'blur(3px)' }}
        animate={{ opacity: 1, y: 0, filter: 'blur(0px)', transition: { duration: 0.28, ease: [0.22, 1, 0.36, 1] } }}
        exit={{ opacity: 0, transition: { duration: 0.12 } }}
      >
        {outlet}
      </motion.div>
    </AnimatePresence>
  )
}

/** ⌘, opens Settings and ⌘K the command palette (Ctrl on other systems). */
function useShellShortcuts() {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const shortcut = matchShortcut(e)
      if (!shortcut) return
      e.preventDefault()
      const ui = useUi.getState()
      if (shortcut === 'settings') ui.openSettings()
      else ui.set({ paletteOpen: !ui.paletteOpen })
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])
}

/** Dropping a book anywhere in the window starts an import. Images are left to the screens (covers). */
function useDropToImport(): boolean {
  const [dragging, setDragging] = useState(false)
  useEffect(() => {
    let depth = 0
    const hasFiles = (e: DragEvent) => !!e.dataTransfer?.types.includes('Files')
    const isImage = (e: DragEvent) => [...(e.dataTransfer?.items ?? [])].some((i) => i.type.startsWith('image/'))
    const enter = (e: DragEvent) => {
      if (!hasFiles(e) || isImage(e)) return
      depth++
      setDragging(true)
    }
    const leave = () => {
      depth = Math.max(0, depth - 1)
      if (!depth) setDragging(false)
    }
    const over = (e: DragEvent) => {
      if (hasFiles(e)) e.preventDefault()
    }
    const drop = (e: DragEvent) => {
      if (!hasFiles(e)) return
      // A screen that takes a file itself (the export screen's cover) prevents the default.
      const handled = e.defaultPrevented
      e.preventDefault() // never let the browser navigate to the dropped file
      depth = 0
      setDragging(false)
      const file = e.dataTransfer?.files[0]
      if (!file || file.type.startsWith('image/') || handled) return
      useUi.getState().set({ importFile: file })
    }
    window.addEventListener('dragenter', enter)
    window.addEventListener('dragleave', leave)
    window.addEventListener('dragover', over)
    window.addEventListener('drop', drop)
    return () => {
      window.removeEventListener('dragenter', enter)
      window.removeEventListener('dragleave', leave)
      window.removeEventListener('dragover', over)
      window.removeEventListener('drop', drop)
    }
  }, [])
  return dragging
}

export function AppShell() {
  useApplyTheme()
  useApplyLocale()
  const t = useT()
  useShellShortcuts()
  const dragging = useDropToImport()
  const theme = useResolvedTheme()
  const reduceMotion = useAppearance((s) => s.reduceMotion)
  const stopped = useUi((s) => s.stopped)
  useUpdateNotice()
  useCloseGuard()

  useEffect(() => {
    void useLibrary.getState().load()
    void useServer.getState().load()
  }, [])

  if (stopped) return <StoppedScreen stopped={stopped} />

  return (
    <MotionConfig reducedMotion={reduceMotion ? 'always' : 'user'}>
      <TooltipProvider delayDuration={500}>
        <div className="flex h-full overflow-hidden bg-background">
          <Sidebar />
          <main className="relative min-w-0 flex-1 overflow-hidden">
            <AnimatedOutlet />
          </main>
        </div>
        <input
          id={ADD_BOOK_INPUT_ID}
          type="file"
          hidden
          accept={BOOK_ACCEPT}
          aria-label={t.shell.drop.bookFile}
          onChange={(e) => {
            const file = e.target.files?.[0]
            if (file) useUi.getState().set({ importFile: file })
            e.target.value = ''
          }}
        />
        <AnimatePresence>
          {dragging && (
            <motion.div
              className="pointer-events-none fixed inset-0 z-50 grid place-items-center bg-background/70 backdrop-blur-sm"
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
            >
              <motion.div
                initial={{ scale: 0.96 }}
                animate={{ scale: 1 }}
                className="rounded-2xl border border-dashed border-primary/50 bg-card px-14 py-10 text-center"
                style={{ boxShadow: 'var(--shadow-lift)' }}
              >
                <p className="font-book text-xl">{t.shell.drop.title}</p>
                <p className="mt-1 text-sm text-muted-foreground">{t.shell.drop.formats}</p>
              </motion.div>
            </motion.div>
          )}
        </AnimatePresence>
        <SettingsDialog />
        <CommandPalette />
        <ImportSheet />
        <QuitDialog />
        <Onboarding />
        <Toaster theme={theme} position="top-right" offset={{ top: 56, right: 16 }} />
      </TooltipProvider>
    </MotionConfig>
  )
}
