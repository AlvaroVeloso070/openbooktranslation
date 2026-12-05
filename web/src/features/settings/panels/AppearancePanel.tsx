import { Segmented } from '@/components/Segmented'
import { Switch } from '@/components/ui/switch'
import { switchTheme } from '@/lib/theme'
import { cn } from '@/lib/utils'
import { useAppearance, type Accent, type ThemeMode } from '@/stores/appearance'
import { Group, Row } from '../parts'

const THEMES: { id: ThemeMode; name: string }[] = [
  { id: 'dark', name: 'Graphite' },
  { id: 'light', name: 'Paper' },
  { id: 'system', name: 'Match system' },
]

const ACCENTS: { id: Accent; name: string; hue: number }[] = [
  { id: 'violet', name: 'Violet', hue: 285 },
  { id: 'blue', name: 'Blue', hue: 245 },
  { id: 'teal', name: 'Teal', hue: 185 },
  { id: 'green', name: 'Green', hue: 150 },
  { id: 'amber', name: 'Amber', hue: 70 },
  { id: 'rose', name: 'Rose', hue: 10 },
]

function ThemePreview({ mode }: { mode: 'dark' | 'light' }) {
  const c =
    mode === 'dark'
      ? { bg: '#2a2a2a', side: '#232323', line: '#4a4a48', accent: 'oklch(0.72 0.1 var(--accent-h))' }
      : { bg: '#f3f0ea', side: '#e7e3da', line: '#d1ccc1', accent: 'oklch(0.49 0.11 var(--accent-h))' }
  return (
    <div className="flex h-full w-full overflow-hidden rounded-md" style={{ background: c.bg }}>
      <div className="w-[30%] space-y-1 p-1.5" style={{ background: c.side }}>
        <div className="h-1 w-3/4 rounded-full" style={{ background: c.accent }} />
        <div className="h-1 w-1/2 rounded-full" style={{ background: c.line }} />
        <div className="h-1 w-2/3 rounded-full" style={{ background: c.line }} />
      </div>
      <div className="flex flex-1 gap-1 p-1.5">
        {[0, 1, 2].map((i) => (
          <div key={i} className="h-7 w-5 rounded-[2px]" style={{ background: i === 0 ? c.accent : c.line, opacity: i === 0 ? 0.6 : 1 }} />
        ))}
      </div>
    </div>
  )
}

export function AppearancePanel() {
  const s = useAppearance()
  return (
    <>
      <section>
        <h3 className="text-[0.92rem] font-semibold" id="theme-label">
          Theme
        </h3>
        <div className="mt-3 grid grid-cols-3 gap-3" role="radiogroup" aria-labelledby="theme-label">
          {THEMES.map((t) => (
            <button
              key={t.id}
              type="button"
              role="radio"
              aria-checked={s.theme === t.id}
              onClick={() => switchTheme(t.id)}
              className="group rounded-lg text-center outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              <div
                className={cn(
                  'aspect-[16/10] overflow-hidden rounded-lg p-0.5 ring-2 transition-shadow',
                  s.theme === t.id ? 'ring-primary' : 'ring-transparent group-hover:ring-foreground/15',
                )}
              >
                {t.id === 'system' ? (
                  <div className="relative h-full w-full">
                    <div className="absolute inset-0 [clip-path:polygon(0_0,100%_0,0_100%)]">
                      <ThemePreview mode="dark" />
                    </div>
                    <div className="absolute inset-0 [clip-path:polygon(100%_0,100%_100%,0_100%)]">
                      <ThemePreview mode="light" />
                    </div>
                  </div>
                ) : (
                  <ThemePreview mode={t.id} />
                )}
              </div>
              <p className={cn('mt-2 text-[0.85rem]', s.theme === t.id ? 'text-foreground' : 'text-muted-foreground')}>{t.name}</p>
            </button>
          ))}
        </div>
      </section>
      <Group>
        <Row label="Accent colour" id="accent-label">
          <div className="flex gap-2" role="radiogroup" aria-labelledby="accent-label">
            {ACCENTS.map((a) => (
              <button
                key={a.id}
                type="button"
                role="radio"
                aria-checked={s.accent === a.id}
                aria-label={a.name}
                title={a.name}
                onClick={() => s.set({ accent: a.id })}
                className={cn(
                  'size-5 rounded-full outline-none ring-offset-2 ring-offset-popover transition-[box-shadow,transform] hover:scale-110 focus-visible:ring-2 focus-visible:ring-ring',
                  s.accent === a.id && 'ring-2 ring-foreground/40',
                )}
                style={{ background: `oklch(0.66 0.1 ${a.hue})` }}
              />
            ))}
          </div>
        </Row>
        <Row label="Interface size">
          <Segmented
            aria-label="Interface size"
            value={s.scale}
            onValueChange={(v) => s.set({ scale: v })}
            items={[
              { value: 'small', label: 'Small' },
              { value: 'medium', label: 'Medium' },
              { value: 'large', label: 'Large' },
            ]}
          />
        </Row>
        <Row label="Reduce motion" htmlFor="reduce-motion" hint="Turns off transitions. Your system setting is respected either way.">
          <Switch id="reduce-motion" checked={s.reduceMotion} onCheckedChange={(v) => s.set({ reduceMotion: v })} />
        </Row>
      </Group>
      <p className="text-[0.8rem] text-muted-foreground">Appearance is kept in this browser.</p>
    </>
  )
}
