/**
 * "Use a different location…" (E15-1, ADR 0012): where a command-line engine's tool is, when the
 * app does not find it on PATH or in the standard install folders. Saved as
 * `engines.<id>.cli_path` in the settings; clearing it makes the app look for the tool again.
 * After a change the engine is checked again, so its status says whether the tool was found.
 */
import { Loader2 } from 'lucide-react'
import { useState } from 'react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import type { EngineOut } from '@/lib/api/types'
import { isAbsolutePath } from '@/lib/paths'
import { useEngines } from '@/stores/engines'
import { Cmd } from './parts'
import type { SettingsPanel } from './useSettingsPanel'

export function CliPathField({ engine, panel }: { engine: EngineOut; panel: SettingsPanel }) {
  const saved = panel.settings?.engines?.[engine.id]?.cli_path ?? null
  const [open, setOpen] = useState(saved !== null)
  const [typed, setTyped] = useState<string | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const errorPath = `engines.${engine.id}.cli_path`
  const value = typed ?? saved ?? ''
  const id = `cli-path-${engine.id}`
  const tool = engine.cli_name ?? engine.id

  if (!open)
    return (
      <Button size="sm" variant="link" className="h-auto px-0 text-[0.82rem]" onClick={() => setOpen(true)}>
        Use a different location…
      </Button>
    )

  const store = async (path: string | null) => {
    setSaving(true)
    const ok = await panel.save({ engines: { [engine.id]: { cli_path: path } } }, [errorPath, 'engines'])
    setSaving(false)
    if (!ok) return
    setTyped(null)
    if (path === null) setOpen(false)
    void useEngines.getState().check(engine.id)
  }

  const submit = () => {
    const path = value.trim()
    if (!path) return void store(null)
    if (!isAbsolutePath(path)) return setProblem('Enter the full path, starting with / or a drive letter.')
    setProblem(null)
    void store(path)
  }

  const error = problem ?? panel.error(errorPath) ?? panel.error('engines')
  return (
    <form
      className="space-y-1.5"
      onSubmit={(e) => {
        e.preventDefault()
        submit()
      }}
    >
      <label htmlFor={id} className="text-[0.88rem]">
        Location of <Cmd>{tool}</Cmd>
      </label>
      <p className="text-[0.8rem] leading-relaxed text-muted-foreground">
        Only needed when it is installed outside your PATH and the usual install folders. The file itself or its folder.
      </p>
      <div className="flex flex-wrap items-center gap-2">
        <Input
          id={id}
          value={value}
          onChange={(e) => {
            setTyped(e.target.value)
            setProblem(null)
          }}
          placeholder={`/path/to/${tool}`}
          spellCheck={false}
          autoComplete="off"
          aria-invalid={!!error}
          aria-describedby={error ? `${id}-error` : undefined}
          className="h-8 min-w-0 flex-1 font-mono text-[0.82rem]"
        />
        <Button type="submit" size="sm" variant="outline" disabled={saving || value.trim() === (saved ?? '')}>
          {saving && <Loader2 className="animate-spin" />} Save
        </Button>
        {saved !== null ? (
          <Button type="button" size="sm" variant="ghost" disabled={saving} onClick={() => void store(null)}>
            Find it automatically
          </Button>
        ) : (
          <Button
            type="button"
            size="sm"
            variant="ghost"
            onClick={() => {
              setOpen(false)
              setTyped(null)
              setProblem(null)
            }}
          >
            Cancel
          </Button>
        )}
      </div>
      {error && (
        <p id={`${id}-error`} className="text-[0.8rem] leading-relaxed text-destructive" role="alert">
          {error}
        </p>
      )}
    </form>
  )
}
