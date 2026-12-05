import { BookOpenCheck, ChevronDown, Cpu, FolderOpen, Info, Languages, Loader2, Palette, ShieldCheck, TabletSmartphone, Wrench } from 'lucide-react'
import { AnimatePresence, motion } from 'motion/react'
import { useState, type ReactNode } from 'react'
import { toast } from 'sonner'
import type { EngineId } from '@/api/types'
import { EngineModelSelect, ModelSelect } from '@/components/EngineModelSelect'
import { LanguageSelect } from '@/components/LanguageSelect'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Slider } from '@/components/ui/slider'
import { Switch } from '@/components/ui/switch'
import { Segmented } from '@/components/Segmented'
import { switchTheme } from '@/lib/theme'
import { cn } from '@/lib/utils'
import { ENGINES, ENGINE_KIND_LABEL, MODELS } from '@/mocks/engines'
import { useSettings, type Accent, type Device, type ThemeMode } from '@/stores/settings'
import { useUi, type SettingsSection } from '@/stores/ui'
import { ApiKeyField } from './ApiKeyField'

const SECTIONS: { id: SettingsSection; label: string; icon: typeof Palette }[] = [
  { id: 'general', label: 'Appearance', icon: Palette },
  { id: 'engines', label: 'Engines', icon: Cpu },
  { id: 'translation', label: 'Translation', icon: Languages },
  { id: 'quality', label: 'Quality checks', icon: ShieldCheck },
  { id: 'ereaders', label: 'E-readers', icon: TabletSmartphone },
  { id: 'advanced', label: 'Advanced', icon: Wrench },
  { id: 'about', label: 'About', icon: Info },
]

export function SettingsDialog() {
  const open = useUi((s) => s.settingsOpen)
  const section = useUi((s) => s.settingsSection)
  const set = useUi((s) => s.set)
  const current = SECTIONS.find((s) => s.id === section)!

  return (
    <Dialog open={open} onOpenChange={(o) => set({ settingsOpen: o })}>
      <DialogContent className="flex h-[min(40rem,calc(100vh-4rem))] gap-0 overflow-hidden p-0 sm:max-w-[54rem]">
        <DialogTitle className="sr-only">Settings</DialogTitle>
        <DialogDescription className="sr-only">Appearance, engines and defaults for new books</DialogDescription>
        <nav className="flex w-52 shrink-0 flex-col gap-px border-r border-border bg-sidebar p-3 pt-12 backdrop-blur-xl" aria-label="Settings sections">
          {SECTIONS.map((s) => {
            const Icon = s.icon
            const active = s.id === section
            return (
              <button
                key={s.id}
                type="button"
                onClick={() => set({ settingsSection: s.id })}
                className={cn(
                  'relative flex h-8 items-center gap-2.5 rounded-md px-2 text-[0.92rem] outline-none transition-colors',
                  active ? 'text-foreground' : 'text-foreground/70 hover:text-foreground',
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
                key={section}
                initial={{ opacity: 0, x: 8 }}
                animate={{ opacity: 1, x: 0 }}
                exit={{ opacity: 0, x: -8 }}
                transition={{ duration: 0.16, ease: 'easeOut' }}
                className="space-y-7 px-6 py-6"
              >
                {section === 'general' && <General />}
                {section === 'engines' && <Engines />}
                {section === 'translation' && <Translation />}
                {section === 'quality' && <Quality />}
                {section === 'ereaders' && <Ereaders />}
                {section === 'advanced' && <Advanced />}
                {section === 'about' && <About />}
              </motion.div>
            </AnimatePresence>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  )
}

/* ---------- building blocks ---------- */

function Group({ title, description, children }: { title?: string; description?: string; children: ReactNode }) {
  return (
    <section>
      {title && <h3 className="text-[0.92rem] font-semibold">{title}</h3>}
      {description && <p className="mt-0.5 text-[0.85rem] text-muted-foreground">{description}</p>}
      <div className={cn('divide-y divide-border rounded-xl border border-border bg-card/50', title && 'mt-3')}>{children}</div>
    </section>
  )
}

function Row({ label, hint, children, htmlFor }: { label: string; hint?: ReactNode; children: ReactNode; htmlFor?: string }) {
  return (
    <div className="flex items-center justify-between gap-6 px-4 py-3">
      <div className="min-w-0">
        <label htmlFor={htmlFor} className="text-[0.92rem]">
          {label}
        </label>
        {hint && <p className="mt-0.5 text-[0.8rem] leading-relaxed text-muted-foreground">{hint}</p>}
      </div>
      <div className="shrink-0">{children}</div>
    </div>
  )
}

/* ---------- sections ---------- */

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
      ? { bg: '#2a2a2a', side: '#232323', line: '#4a4a48', text: '#8c8a84', accent: 'oklch(0.72 0.1 var(--accent-h))' }
      : { bg: '#f3f0ea', side: '#e7e3da', line: '#d1ccc1', text: '#a39e93', accent: 'oklch(0.56 0.11 var(--accent-h))' }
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

function General() {
  const s = useSettings()
  return (
    <>
      <section>
        <h3 className="text-[0.92rem] font-semibold">Theme</h3>
        <div className="mt-3 grid grid-cols-3 gap-3" role="radiogroup" aria-label="Theme">
          {THEMES.map((t) => (
            <button key={t.id} type="button" role="radio" aria-checked={s.theme === t.id} onClick={() => switchTheme(t.id)} className="group text-center">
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
        <Row label="Accent colour">
          <div className="flex gap-2" role="radiogroup" aria-label="Accent colour">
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
                  'size-5 rounded-full ring-offset-2 ring-offset-popover transition-[box-shadow,transform] hover:scale-110',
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
        <Row label="Reduce motion" hint="Turns off transitions. Your system setting is respected either way.">
          <Switch checked={s.reduceMotion} onCheckedChange={(v) => s.set({ reduceMotion: v })} />
        </Row>
      </Group>
    </>
  )
}

const STATUS_TEXT = {
  ok: ['Ready', 'text-ok bg-ok/12'],
  auth_required: ['Needs setup', 'text-warn bg-warn/12'],
  not_installed: ['Not installed', 'text-muted-foreground bg-foreground/[0.06]'],
  error: ['Not responding', 'text-destructive bg-destructive/12'],
} as const

const SETUP: Partial<Record<EngineId, ReactNode>> = {
  'claude-subscription': (
    <>
      Sign in once with the Claude app or by running <Cmd>claude</Cmd> in a terminal. OpenBookTranslation never sees your credentials.
    </>
  ),
  'codex-cli': (
    <>
      Install it with <Cmd>npm install -g @openai/codex</Cmd>, then sign in with <Cmd>codex login</Cmd>.
    </>
  ),
  'gemini-cli': (
    <>
      Run <Cmd>gemini</Cmd> once in a terminal and choose “Login with Google”.
    </>
  ),
}

function Cmd({ children }: { children: ReactNode }) {
  return <code className="rounded bg-foreground/[0.07] px-1 py-0.5 font-mono text-[0.78rem] text-foreground/90">{children}</code>
}

function Engines() {
  const health = useSettings((s) => s.health)
  const focus = useUi((s) => s.settingsEngine)
  const [open, setOpen] = useState<string | null>(focus ?? 'anthropic-api')
  const [checking, setChecking] = useState<string | null>(null)
  const ollamaHost = useSettings((s) => s.ollamaHost)
  const [models, setModels] = useState<Record<string, string>>(() => Object.fromEntries(ENGINES.map((e) => [e.id, MODELS[e.id][0].id])))

  const check = async (id: EngineId) => {
    setChecking(id)
    await new Promise((r) => setTimeout(r, 900))
    setChecking(null)
    const status = health[id]
    if (status === 'ok') toast(`${ENGINES.find((e) => e.id === id)!.display_name} is ready`)
    else toast.error(`${ENGINES.find((e) => e.id === id)!.display_name} is ${STATUS_TEXT[status][0].toLowerCase()}`)
  }

  return (
    <>
      <p className="text-[0.88rem] text-muted-foreground">
        Engines are the AI services that do the translating. Use the ones you already pay for, or run models on this computer.
      </p>
      <div className="divide-y divide-border rounded-xl border border-border bg-card/50">
        {ENGINES.map((e) => {
          const status = health[e.id]
          const expanded = open === e.id
          return (
            <div key={e.id}>
              <button
                type="button"
                onClick={() => setOpen(expanded ? null : e.id)}
                aria-expanded={expanded}
                className="flex w-full items-center gap-3 px-4 py-3 text-left"
              >
                <div className="min-w-0 flex-1">
                  <p className="text-[0.92rem]">{e.display_name}</p>
                  <p className="text-[0.8rem] text-muted-foreground">{ENGINE_KIND_LABEL[e.kind]}</p>
                </div>
                <span className={cn('rounded-full px-2 py-0.5 text-[0.75rem]', STATUS_TEXT[status][1])}>{STATUS_TEXT[status][0]}</span>
                <ChevronDown className={cn('size-4 text-muted-foreground transition-transform duration-200', expanded && 'rotate-180')} />
              </button>
              <AnimatePresence initial={false}>
                {expanded && (
                  <motion.div
                    initial={{ height: 0, opacity: 0 }}
                    animate={{ height: 'auto', opacity: 1 }}
                    exit={{ height: 0, opacity: 0 }}
                    transition={{ duration: 0.22, ease: [0.22, 1, 0.36, 1] }}
                    className="overflow-hidden"
                  >
                    <div className="space-y-4 px-4 pb-4">
                      <p className="text-[0.85rem] leading-relaxed text-muted-foreground">{SETUP[e.id] ?? e.setup_hint}</p>
                      {e.id === 'anthropic-api' && <ApiKeyField />}
                      {e.id === 'ollama' && (
                        <div className="flex items-center gap-3">
                          <label htmlFor="ollama-host" className="text-[0.88rem]">
                            Server
                          </label>
                          <Input
                            id="ollama-host"
                            value={ollamaHost}
                            onChange={(ev) => useSettings.getState().set({ ollamaHost: ev.target.value })}
                            className="h-8 max-w-64 font-mono text-[0.82rem]"
                          />
                        </div>
                      )}
                      <div className="flex items-center justify-between gap-3">
                        <div className="flex items-center gap-3">
                          <label className="text-[0.88rem]" htmlFor={`model-${e.id}`}>
                            Default model
                          </label>
                          <ModelSelect id={`model-${e.id}`} engine={e.id} value={models[e.id]} onChange={(m) => setModels((x) => ({ ...x, [e.id]: m }))} />
                        </div>
                        {e.id !== 'anthropic-api' && (
                          <Button size="sm" variant="outline" onClick={() => check(e.id)} disabled={checking === e.id}>
                            {checking === e.id && <Loader2 className="animate-spin" />} Check now
                          </Button>
                        )}
                      </div>
                    </div>
                  </motion.div>
                )}
              </AnimatePresence>
            </div>
          )
        })}
      </div>
    </>
  )
}

function Translation() {
  const d = useSettings((s) => s.defaults)
  const patch = useSettings((s) => s.patch)
  return (
    <>
      <p className="text-[0.88rem] text-muted-foreground">Defaults for books you add from now on. Each book can change them in its own settings.</p>
      <Group>
        <Row label="Translate into" htmlFor="def-target">
          <LanguageSelect id="def-target" value={d.targetLanguage} onChange={(v) => patch('defaults', { targetLanguage: v })} />
        </Row>
        <Row label="Engine and model" htmlFor="def-engine">
          <EngineModelSelect id="def-engine" engine={d.engine} model={d.model} onChange={(engine, model) => patch('defaults', { engine, model })} />
        </Row>
        <Row label="Effort" hint="How long the model thinks before translating. Higher is slower and more careful.">
          <Segmented
            aria-label="Effort"
            value={d.effort}
            onValueChange={(v) => patch('defaults', { effort: v })}
            items={[
              { value: 'low', label: 'Low' },
              { value: 'medium', label: 'Medium' },
              { value: 'high', label: 'High' },
            ]}
          />
        </Row>
        <Row label="Parallel requests" hint="More is faster but reaches rate limits sooner.">
          <div className="flex w-48 items-center gap-3">
            <Slider min={1} max={16} step={1} value={[d.concurrency]} onValueChange={([v]) => patch('defaults', { concurrency: v })} />
            <span className="w-5 text-right text-[0.88rem] tabular">{d.concurrency}</span>
          </div>
        </Row>
        <Row label="Approach">
          <Segmented
            aria-label="Approach"
            value={d.preset}
            onValueChange={(v) => patch('defaults', { preset: v })}
            items={[
              { value: 'quality', label: 'Careful' },
              { value: 'fast', label: 'Quick' },
            ]}
          />
        </Row>
      </Group>
      <Group title="Chunks" description="How the book is cut into requests. The defaults suit most books.">
        <Row label="Chunk size" hint="Tokens of source text per request." htmlFor="def-chunk">
          <div className="flex items-center gap-2">
            <Input
              id="def-chunk"
              type="number"
              min={200}
              max={8000}
              step={100}
              value={d.chunkTokens}
              onChange={(e) => patch('defaults', { chunkTokens: Number(e.target.value) })}
              className="h-8 w-24 tabular"
            />
            <span className="text-[0.82rem] text-muted-foreground">tokens</span>
          </div>
        </Row>
        <Row label="Context" hint="Earlier paragraphs sent along so the tone carries over." htmlFor="def-context">
          <div className="flex items-center gap-2">
            <Input
              id="def-context"
              type="number"
              min={0}
              max={50}
              value={d.contextBlocks}
              onChange={(e) => patch('defaults', { contextBlocks: Number(e.target.value) })}
              className="h-8 w-20 tabular"
            />
            <span className="text-[0.82rem] text-muted-foreground">paragraphs</span>
          </div>
        </Row>
      </Group>
    </>
  )
}

function Quality() {
  const q = useSettings((s) => s.quality)
  const patch = useSettings((s) => s.patch)
  return (
    <Group>
      <Row label="Read the book first" hint="Finds names and key terms for the glossary and notes the style before translating.">
        <Switch checked={q.analyze} onCheckedChange={(v) => patch('quality', { analyze: v })} />
      </Row>
      <Row label="Check each translation" hint="Free checks: missing text, untranslated passages, wrong language, broken formatting.">
        <Switch checked={q.checks} onCheckedChange={(v) => patch('quality', { checks: v })} />
      </Row>
      <Row label="Let the engine fix what the checks find" hint="Sends flagged paragraphs back for a second pass. Uses more of your plan.">
        <Switch checked={q.llmReview} onCheckedChange={(v) => patch('quality', { llmReview: v })} />
      </Row>
      <Row label="Second pass covers">
        <Select value={q.llmScope} onValueChange={(v) => patch('quality', { llmScope: v as typeof q.llmScope })} disabled={!q.llmReview}>
          <SelectTrigger className="min-w-44">
            <SelectValue />
          </SelectTrigger>
          <SelectContent position="popper">
            <SelectItem value="findings">Flagged paragraphs</SelectItem>
            <SelectItem value="all">Every paragraph</SelectItem>
          </SelectContent>
        </Select>
      </Row>
    </Group>
  )
}

function Ereaders() {
  const e = useSettings((s) => s.ereader)
  const patch = useSettings((s) => s.patch)
  return (
    <>
      <p className="text-[0.88rem] text-muted-foreground">What EPUB exports are prepared for, unless you choose otherwise when exporting.</p>
      <Group>
        <Row label="Prepare EPUBs for">
          <Select value={e.device} onValueChange={(v) => patch('ereader', { device: v as Device })}>
            <SelectTrigger className="min-w-44">
              <SelectValue />
            </SelectTrigger>
            <SelectContent position="popper">
              <SelectItem value="generic">Any reading app</SelectItem>
              <SelectItem value="kindle">Kindle</SelectItem>
              <SelectItem value="kobo">Kobo</SelectItem>
            </SelectContent>
          </Select>
        </Row>
        <Row label="Add page numbers" hint="So Kindle and Kobo show “page 12 of 340” instead of locations.">
          <Switch checked={e.pageNumbers} onCheckedChange={(v) => patch('ereader', { pageNumbers: v })} />
        </Row>
        <Row label="Characters per page" hint="1,850 matches Kindle’s page numbers." htmlFor="er-cpp">
          <Input
            id="er-cpp"
            type="number"
            min={500}
            max={10000}
            step={50}
            value={e.charsPerPage}
            onChange={(ev) => patch('ereader', { charsPerPage: Number(ev.target.value) })}
            className="h-8 w-24 tabular"
            disabled={!e.pageNumbers}
          />
        </Row>
      </Group>
    </>
  )
}

function Advanced() {
  const a = useSettings((s) => s.advanced)
  const patch = useSettings((s) => s.patch)
  return (
    <Group>
      <Row label="Library folder" hint={<span className="font-mono">{a.dataDir}</span>}>
        <Button size="sm" variant="outline" onClick={() => toast('Opened in the file manager')}>
          <FolderOpen /> Show
        </Button>
      </Row>
      <Row label="Port" hint="The app only listens on this computer (127.0.0.1)." htmlFor="adv-port">
        <Input id="adv-port" type="number" value={a.port} onChange={(e) => patch('advanced', { port: Number(e.target.value) })} className="h-8 w-24 tabular" />
      </Row>
      <Row label="Open the browser on start">
        <Switch checked={a.openBrowser} onCheckedChange={(v) => patch('advanced', { openBrowser: v })} />
      </Row>
      <Row label="Log detail">
        <Select value={a.logLevel} onValueChange={(v) => patch('advanced', { logLevel: v as typeof a.logLevel })}>
          <SelectTrigger className="min-w-32">
            <SelectValue />
          </SelectTrigger>
          <SelectContent position="popper">
            <SelectItem value="error">Errors</SelectItem>
            <SelectItem value="warning">Warnings</SelectItem>
            <SelectItem value="info">Normal</SelectItem>
            <SelectItem value="debug">Everything</SelectItem>
          </SelectContent>
        </Select>
      </Row>
    </Group>
  )
}

function About() {
  return (
    <div className="flex flex-col items-center py-6 text-center">
      <BookOpenCheck className="size-10 text-primary" strokeWidth={1.4} />
      <p className="mt-4 font-book text-2xl">
        OpenBook<span className="italic text-muted-foreground">Translation</span>
      </p>
      <p className="mt-1 text-[0.88rem] text-muted-foreground">Version 0.2.0 prototype</p>
      <p className="mt-5 max-w-sm text-[0.88rem] leading-relaxed text-muted-foreground">
        Translates whole books with the AI services you already use. Runs on your computer, sends no telemetry, and is free software under the Apache 2.0
        license.
      </p>
    </div>
  )
}
