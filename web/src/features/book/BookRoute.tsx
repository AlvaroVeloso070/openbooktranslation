/**
 * The frame of a book's screens: loads the project (`GET /api/projects/{slug}`) and hands it to
 * the child route through `useBook()` (./useBook.ts). Shows a loading state, and a "not in your library"
 * page for an unknown slug.
 */
import { Loader2 } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, Outlet, useParams } from 'react-router'
import { useT } from '@/i18n'
import type { ApiError } from '@/lib/api/client'
import { api } from '@/lib/api/client'
import type { ProjectOut } from '@/lib/api/types'
import { useLibrary } from '@/stores/library'
import type { BookContext } from './useBook'

type State = { slug: string; book: ProjectOut | null; error: ApiError | null }

export function BookRoute() {
  const { slug = '' } = useParams()
  const t = useT()
  const [state, setState] = useState<State>({ slug, book: null, error: null })
  // The slug on screen: answers for a book the user has left are dropped.
  const shown = useRef(slug)
  useEffect(() => {
    shown.current = slug
  }, [slug])

  const reload = useCallback(async () => {
    try {
      const book = await api.project(slug, { toast: false })
      if (shown.current !== slug) return null
      setState({ slug, book, error: null })
      // Keep the library entry (sidebar, palette) in step with the details.
      useLibrary.getState().opened(book)
      return book
    } catch (error) {
      if (shown.current !== slug) return null
      setState((s) => ({ slug, book: s.slug === slug ? s.book : null, error: error as ApiError }))
      return null
    }
  }, [slug])

  useEffect(() => {
    void reload()
  }, [reload])

  // Until the new book has loaded, show nothing of the previous one.
  const current = state.slug === slug ? state : { slug, book: null, error: null }
  if (current.error && !current.book) return <BookError error={current.error} />
  if (!current.book)
    return (
      <div className="grid h-full place-items-center text-muted-foreground" role="status">
        <Loader2 className="size-5 animate-spin" aria-label={t.book.route.loading} />
      </div>
    )
  return <Outlet context={{ book: current.book, reload } satisfies BookContext} />
}

function BookError({ error }: { error: ApiError }) {
  const t = useT().book.route
  const missing = error.status === 404
  return (
    <div className="grid h-full place-items-center p-10 text-center">
      <div className="max-w-md">
        <h1 className="font-book text-xl">{missing ? t.notInLibrary : t.couldNotOpen}</h1>
        <p className="mt-1.5 text-muted-foreground">
          {missing ? t.mayBeRemoved : error.message}{' '}
          <Link to="/" className="text-primary underline-offset-4 hover:underline">
            {t.backToLibrary}
          </Link>
        </p>
      </div>
    </div>
  )
}
