import { AnimatePresence, MotionConfig, motion } from 'motion/react'
import { useEffect, useState } from 'react'
import { useLocation, useOutlet } from 'react-router'
import { Toaster } from '@/components/ui/sonner'
import { TooltipProvider } from '@/components/ui/tooltip'
import { useApplyTheme, useResolvedTheme } from '@/lib/theme'
import { SettingsDialog } from '@/features/settings/SettingsDialog'
import { ImportSheet } from '@/features/library/ImportSheet'
import { useSettings } from '@/stores/settings'
import { useUi } from '@/stores/ui'
import { CommandPalette } from './CommandPalette'
import { Sidebar } from './Sidebar'

/** Route content fades and settles in; the old page leaves quickly so nothing waits on it. */
function AnimatedOutlet() {
  const location = useLocation()
  const outlet = useOutlet()
  // Keep the book's sub-pages apart, but not every query-string change.
  const key = location.pathname
  return (
    <AnimatePresence mode="popLayout" initial={false}>
      <motion.div
        key={key}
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

export function AppShell() {
  useApplyTheme()
  const theme = useResolvedTheme()
  const reduceMotion = useSettings((s) => s.reduceMotion)
  const [dragging, setDragging] = useState(false)

  // ⌘, opens Settings and ⌘K the command palette, as in macOS apps.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const mod = e.metaKey || e.ctrlKey
      if (mod && e.key === ',') {
        e.preventDefault()
        useUi.getState().openSettings()
      }
      if (mod && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        useUi.getState().set({ paletteOpen: !useUi.getState().paletteOpen })
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  // Dropping a book anywhere in the window starts an import.
  useEffect(() => {
    let depth = 0
    const hasFiles = (e: DragEvent) => e.dataTransfer?.types.includes('Files')
    // Images are covers (the export screen takes them), not books.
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
    const over = (e: DragEvent) => hasFiles(e) && e.preventDefault()
    const drop = (e: DragEvent) => {
      if (!hasFiles(e)) return
      e.preventDefault()
      depth = 0
      setDragging(false)
      const file = e.dataTransfer?.files[0]
      // The export screen takes cover images itself.
      if (file && !file.type.startsWith('image/')) useUi.getState().set({ importFile: { name: file.name, size: file.size } })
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

  return (
    <MotionConfig reducedMotion={reduceMotion ? 'always' : 'user'}>
      <TooltipProvider delayDuration={500}>
        <div className="flex h-full overflow-hidden bg-background">
          <Sidebar />
          <main className="relative min-w-0 flex-1 overflow-hidden">
            <AnimatedOutlet />
          </main>
        </div>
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
                <p className="font-book text-xl">Drop to add the book</p>
                <p className="mt-1 text-sm text-muted-foreground">EPUB, PDF, Word, Markdown or plain text</p>
              </motion.div>
            </motion.div>
          )}
        </AnimatePresence>
        <SettingsDialog />
        <CommandPalette />
        <ImportSheet />
        <Toaster theme={theme} position="top-right" offset={{ top: 56, right: 16 }} />
      </TooltipProvider>
    </MotionConfig>
  )
}
