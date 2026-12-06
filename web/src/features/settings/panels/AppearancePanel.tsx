import { InterfaceLanguage } from '@/components/InterfaceLanguage'
import { Segmented } from '@/components/Segmented'
import { Switch } from '@/components/ui/switch'
import { useT } from '@/i18n'
import { switchTheme } from '@/lib/theme'
import { cn } from '@/lib/utils'
import { useAppearance, type Accent, type ThemeMode } from '@/stores/appearance'
import { Group, Row } from '../parts'

const THEMES: ThemeMode[] = ['dark', 'light', 'system']

const ACCENTS: { id: Accent; hue: number }[] = [
  { id: 'violet', hue: 285 },
  { id: 'blue', hue: 245 },
  { id: 'teal', hue: 185 },
  { id: 'green', hue: 150 },
  { id: 'amber', hue: 70 },
  { id: 'rose', hue: 10 },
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
  const t = useT()
  const a = t.settings.appearance
  return (
    <>
      <Group>
        <Row label={t.common.interfaceLanguage} id="interface-language-label" hint={t.common.interfaceLanguageHint}>
          <InterfaceLanguage />
        </Row>
      </Group>
      <section>
        <h3 className="text-[0.92rem] font-semibold" id="theme-label">
          {a.theme}
        </h3>
        <div className="mt-3 grid grid-cols-3 gap-3" role="radiogroup" aria-labelledby="theme-label">
          {THEMES.map((id) => (
            <button
              key={id}
              type="button"
              role="radio"
              aria-checked={s.theme === id}
              onClick={() => switchTheme(id)}
              className="group rounded-lg text-center outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              <div
                className={cn(
                  'aspect-[16/10] overflow-hidden rounded-lg p-0.5 ring-2 transition-shadow',
                  s.theme === id ? 'ring-primary' : 'ring-transparent group-hover:ring-foreground/15',
                )}
              >
                {id === 'system' ? (
                  <div className="relative h-full w-full">
                    <div className="absolute inset-0 [clip-path:polygon(0_0,100%_0,0_100%)]">
                      <ThemePreview mode="dark" />
                    </div>
                    <div className="absolute inset-0 [clip-path:polygon(100%_0,100%_100%,0_100%)]">
                      <ThemePreview mode="light" />
                    </div>
                  </div>
                ) : (
                  <ThemePreview mode={id} />
                )}
              </div>
              <p className={cn('mt-2 text-[0.85rem]', s.theme === id ? 'text-foreground' : 'text-muted-foreground')}>{a.themes[id]}</p>
            </button>
          ))}
        </div>
      </section>
      <Group>
        <Row label={a.accent} id="accent-label">
          <div className="flex gap-2" role="radiogroup" aria-labelledby="accent-label">
            {ACCENTS.map((c) => (
              <button
                key={c.id}
                type="button"
                role="radio"
                aria-checked={s.accent === c.id}
                aria-label={a.accents[c.id]}
                title={a.accents[c.id]}
                onClick={() => s.set({ accent: c.id })}
                className={cn(
                  'size-5 rounded-full outline-none ring-offset-2 ring-offset-popover transition-[box-shadow,transform] hover:scale-110 focus-visible:ring-2 focus-visible:ring-ring',
                  s.accent === c.id && 'ring-2 ring-foreground/40',
                )}
                style={{ background: `oklch(0.66 0.1 ${c.hue})` }}
              />
            ))}
          </div>
        </Row>
        <Row label={a.scale}>
          <Segmented
            aria-label={a.scale}
            value={s.scale}
            onValueChange={(v) => s.set({ scale: v })}
            items={(['small', 'medium', 'large'] as const).map((v) => ({ value: v, label: a.scales[v] }))}
          />
        </Row>
        <Row label={a.reduceMotion} htmlFor="reduce-motion" hint={a.reduceMotionHint}>
          <Switch id="reduce-motion" checked={s.reduceMotion} onCheckedChange={(v) => s.set({ reduceMotion: v })} />
        </Row>
      </Group>
      <p className="text-[0.8rem] text-muted-foreground">{a.keptInBrowser}</p>
    </>
  )
}
