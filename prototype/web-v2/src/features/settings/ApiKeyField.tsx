/**
 * Anthropic API key entry. The prototype simulates the flow the real app would have:
 *
 * 1. The key goes once to the local backend (`PUT /api/engines/anthropic-api/key`, PROPOSED),
 *    which stores it in the OS keychain through `keyring` and never writes it to disk or logs.
 * 2. The engine reads it from the keychain when it starts; `ANTHROPIC_API_KEY` in the
 *    environment still wins, as ADR 0002 says.
 * 3. The UI only ever gets back where it is stored and its last four characters.
 */
import { Check, Eye, EyeOff, KeyRound, Loader2 } from 'lucide-react'
import { AnimatePresence, motion } from 'motion/react'
import { useState } from 'react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { formatDate } from '@/lib/format'
import { useSettings } from '@/stores/settings'

function keychainName(): string {
  const p = navigator.platform.toLowerCase()
  if (p.includes('mac')) return 'macOS Keychain'
  if (p.includes('win')) return 'Windows Credential Manager'
  return 'the system keyring (Secret Service)'
}

const wait = (ms: number) => new Promise((r) => setTimeout(r, ms))

export function ApiKeyField() {
  const stored = useSettings((s) => s.anthropicKey)
  const health = useSettings((s) => s.health)
  const [value, setValue] = useState('')
  const [reveal, setReveal] = useState(false)
  const [busy, setBusy] = useState<null | 'save' | 'test' | 'remove'>(null)
  const [error, setError] = useState<string | null>(null)
  const [replacing, setReplacing] = useState(false)
  const [tested, setTested] = useState<string | null>(null)

  const save = async () => {
    const key = value.trim()
    if (!key.startsWith('sk-ant-') || key.length < 24) {
      setError('This does not look like an Anthropic API key. Keys start with “sk-ant-”. Create one in the Anthropic Console under API keys.')
      return
    }
    setError(null)
    setBusy('save')
    await wait(700)
    useSettings.getState().set({
      anthropicKey: { last4: key.slice(-4), savedAt: new Date().toISOString(), backend: keychainName() },
      health: { ...health, 'anthropic-api': 'ok' },
    })
    setValue('')
    setReveal(false)
    setReplacing(false)
    setBusy(null)
    setTested(null)
    toast('API key saved', { description: `Stored in ${keychainName()}. The Anthropic API engine is ready.` })
  }

  const test = async () => {
    setBusy('test')
    await wait(900)
    setBusy(null)
    setTested(`Connected in ${Math.round(220 + Math.random() * 180)} ms`)
  }

  const remove = async () => {
    setBusy('remove')
    await wait(400)
    useSettings.getState().set({ anthropicKey: null, health: { ...health, 'anthropic-api': 'auth_required' } })
    setBusy(null)
    setTested(null)
    toast('API key removed from the keychain')
  }

  if (stored && !replacing)
    return (
      <div className="space-y-3">
        <div className="flex items-center gap-3 rounded-lg border border-border bg-foreground/[0.025] px-3 py-2.5">
          <KeyRound className="size-4 text-muted-foreground" />
          <div className="min-w-0 flex-1">
            <p className="font-mono text-[0.85rem] tracking-wide">sk-ant-••••••••{stored.last4}</p>
            <p className="text-xs text-muted-foreground">
              In {stored.backend}, since {formatDate(stored.savedAt)}
            </p>
          </div>
          <AnimatePresence mode="wait">
            {tested && (
              <motion.span key={tested} initial={{ opacity: 0, x: 6 }} animate={{ opacity: 1, x: 0 }} className="flex items-center gap-1 text-xs text-ok">
                <Check className="size-3.5" /> {tested}
              </motion.span>
            )}
          </AnimatePresence>
        </div>
        <div className="flex gap-2">
          <Button size="sm" variant="outline" onClick={test} disabled={!!busy}>
            {busy === 'test' && <Loader2 className="animate-spin" />} Test connection
          </Button>
          <Button size="sm" variant="ghost" onClick={() => setReplacing(true)} disabled={!!busy}>
            Replace key
          </Button>
          <Button size="sm" variant="ghost" className="ml-auto text-destructive hover:text-destructive" onClick={remove} disabled={!!busy}>
            Remove
          </Button>
        </div>
      </div>
    )

  return (
    <div className="space-y-2">
      <div className="flex gap-2">
        <div className="relative flex-1">
          <Input
            type={reveal ? 'text' : 'password'}
            value={value}
            onChange={(e) => {
              setValue(e.target.value)
              setError(null)
            }}
            onKeyDown={(e) => e.key === 'Enter' && save()}
            placeholder="sk-ant-api03-…"
            autoComplete="off"
            spellCheck={false}
            aria-label="Anthropic API key"
            aria-invalid={!!error}
            className="pr-9 font-mono text-[0.85rem]"
          />
          <button
            type="button"
            onClick={() => setReveal((r) => !r)}
            className="absolute right-1.5 top-1/2 grid size-6 -translate-y-1/2 place-items-center rounded text-muted-foreground hover:text-foreground"
            aria-label={reveal ? 'Hide key' : 'Show key'}
          >
            {reveal ? <EyeOff className="size-3.5" /> : <Eye className="size-3.5" />}
          </button>
        </div>
        <Button onClick={save} disabled={!value.trim() || !!busy}>
          {busy === 'save' && <Loader2 className="animate-spin" />} Save key
        </Button>
        {replacing && (
          <Button variant="ghost" onClick={() => setReplacing(false)}>
            Cancel
          </Button>
        )}
      </div>
      <AnimatePresence>
        {error && (
          <motion.p
            initial={{ opacity: 0, height: 0 }}
            animate={{ opacity: 1, height: 'auto' }}
            exit={{ opacity: 0, height: 0 }}
            className="text-xs text-destructive"
          >
            {error}
          </motion.p>
        )}
      </AnimatePresence>
      <p className="text-xs leading-relaxed text-muted-foreground">
        The key is kept in {keychainName()}, not in the app’s files, and is only sent to Anthropic. If <code className="font-mono">ANTHROPIC_API_KEY</code> is
        set when the app starts, that one is used instead.
      </p>
    </div>
  )
}
