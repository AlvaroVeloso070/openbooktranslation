import { Link, useRouteError } from 'react-router'
import { useT } from '@/i18n'

/** Shown when a screen throws while rendering. */
export function RouteError() {
  const error = useRouteError()
  const t = useT()
  return (
    <div className="grid h-full place-items-center p-10 text-center">
      <div className="max-w-lg">
        <h1 className="font-book text-xl">{t.shell.errors.screen}</h1>
        <p className="mt-2 font-mono text-xs text-muted-foreground">{error instanceof Error ? error.message : String(error)}</p>
        <a href="/" className="mt-4 inline-block text-primary underline-offset-4 hover:underline">
          {t.shell.errors.backToLibrary}
        </a>
      </div>
    </div>
  )
}

/** An address the app does not know. */
export function NotFound() {
  const t = useT()
  return (
    <div className="grid h-full place-items-center p-10 text-center">
      <div>
        <h1 className="font-book text-xl">{t.shell.errors.notFound}</h1>
        <p className="mt-1.5 text-muted-foreground">
          <Link to="/" className="text-primary underline-offset-4 hover:underline">
            {t.shell.errors.backToLibrary}
          </Link>
        </p>
      </div>
    </div>
  )
}
