/**
 * Prototype-only controls to put a run into each state (rate limit, failures, speed). Not part of
 * the product: it is styled apart on purpose.
 */
import { FlaskConical } from 'lucide-react'
import { useMatch } from 'react-router'
import { Button } from '@/components/ui/button'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Segmented } from '@/components/Segmented'
import { useLibrary } from '@/stores/library'
import { useSettings } from '@/stores/settings'

export function DemoControls() {
  const slug = useMatch('/books/:slug/*')?.params.slug
  const speed = useLibrary((s) => s.speed)
  const failRate = useLibrary((s) => s.failRate)
  const run = useLibrary((s) => (slug ? s.runs[slug] : undefined))
  const lib = useLibrary.getState()
  const health = useSettings((s) => s.health)

  return (
    <Popover>
      <PopoverTrigger asChild>
        <button
          type="button"
          className="grid size-7 place-items-center rounded-md border border-dashed border-foreground/20 text-muted-foreground transition-colors hover:text-foreground"
          aria-label="Prototype controls"
        >
          <FlaskConical className="size-3.5" />
        </button>
      </PopoverTrigger>
      <PopoverContent side="top" align="start" className="w-80 space-y-4 text-sm">
        <div>
          <p className="font-medium">Prototype controls</p>
          <p className="text-xs text-muted-foreground">Simulate states the real backend would send.</p>
        </div>
        <div className="space-y-1.5">
          <p className="text-xs text-muted-foreground">Simulated speed</p>
          <Segmented
            aria-label="Simulated speed"
            value={String(speed)}
            onValueChange={(v) => lib.setSim({ speed: Number(v) })}
            items={[1, 10, 60, 300].map((s) => ({ value: String(s), label: `×${s}` }))}
          />
        </div>
        <div className="space-y-1.5">
          <p className="text-xs text-muted-foreground">Chunk failures</p>
          <Segmented
            aria-label="Chunk failures"
            value={String(failRate)}
            onValueChange={(v) => lib.setSim({ failRate: Number(v) })}
            items={[
              { value: '0', label: 'None' },
              { value: '0.015', label: 'Few' },
              { value: '0.15', label: 'Many' },
            ]}
          />
        </div>
        {slug && (
          <div className="space-y-1.5">
            <p className="text-xs text-muted-foreground">This book’s run</p>
            <div className="flex flex-wrap gap-1.5">
              <Button size="sm" variant="outline" disabled={run?.status !== 'running'} onClick={() => lib.rateLimit(slug, 40)}>
                Hit a rate limit
              </Button>
            </div>
          </div>
        )}
        <div className="space-y-1.5">
          <p className="text-xs text-muted-foreground">Engine checks</p>
          <div className="flex flex-wrap gap-1.5">
            <Button
              size="sm"
              variant="outline"
              onClick={() => useSettings.getState().set({ health: { ...health, 'codex-cli': health['codex-cli'] === 'ok' ? 'not_installed' : 'ok' } })}
            >
              Toggle Codex installed
            </Button>
            <Button
              size="sm"
              variant="outline"
              onClick={() => {
                localStorage.removeItem('obt.prototype.settings')
                location.reload()
              }}
            >
              Reset settings
            </Button>
          </div>
        </div>
      </PopoverContent>
    </Popover>
  )
}
