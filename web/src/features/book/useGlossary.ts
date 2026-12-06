/** The book's glossary (`GET /api/projects/{slug}/glossary`) for the Translate screen's card. */
import { useCallback, useEffect, useState } from 'react'
import { api } from '@/lib/api/client'
import type { GlossaryEntry } from '@/lib/api/types'

/** The glossary, `null` until loaded (or when it cannot be: the card then shows no count). */
const fetchEntries = (slug: string) =>
  api.glossary(slug, { toast: false }).then(
    (g) => g.entries,
    () => null,
  )

export function useGlossary(slug: string) {
  const [loaded, setLoaded] = useState<{ slug: string; entries: GlossaryEntry[] | null }>({ slug, entries: null })

  useEffect(() => {
    let live = true
    void fetchEntries(slug).then((entries) => live && setLoaded({ slug, entries }))
    return () => {
      live = false
    }
  }, [slug])

  /** Load it again (after the analysis or a save). */
  const reload = useCallback(async () => {
    const entries = await fetchEntries(slug)
    if (entries) setLoaded({ slug, entries })
  }, [slug])

  return { entries: loaded.slug === slug ? loaded.entries : null, reload }
}
