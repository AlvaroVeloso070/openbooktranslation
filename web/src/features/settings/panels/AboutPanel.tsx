import { BookOpenCheck } from 'lucide-react'
import { useEffect } from 'react'
import { useServer } from '@/stores/server'

export function AboutPanel() {
  const health = useServer((s) => s.health)
  const offline = useServer((s) => s.offline)
  useEffect(() => {
    void useServer.getState().load()
  }, [])
  return (
    <div className="flex flex-col items-center py-6 text-center">
      <BookOpenCheck className="size-10 text-primary" strokeWidth={1.4} />
      <p className="mt-4 font-book text-2xl">
        OpenBook<span className="italic text-muted-foreground">Translation</span>
      </p>
      <p className="mt-1 text-[0.88rem] text-muted-foreground" data-testid="app-version">
        {health ? `Version ${health.version}` : offline ? 'The local server is not reachable' : 'Checking the version…'}
      </p>
      {health?.engine_override && (
        <p className="mt-2 rounded-full bg-warn/12 px-2.5 py-0.5 text-[0.78rem] text-warn">
          Every job runs on the “{health.engine_override}” engine (demo mode)
        </p>
      )}
      <p className="mt-5 max-w-sm text-[0.88rem] leading-relaxed text-muted-foreground">
        Translates whole books with the AI services you already use. Runs on your computer, sends no telemetry, and is free software under the Apache 2.0
        license.
      </p>
      <a
        href="https://github.com/AlvaroVeloso070/openbooktranslation"
        target="_blank"
        rel="noreferrer"
        className="mt-4 text-[0.88rem] text-primary underline-offset-4 hover:underline"
      >
        Source code and documentation
      </a>
    </div>
  )
}
