import { useOutletContext } from 'react-router'
import type { ProjectOut } from '@/lib/api/types'

/** What `BookRoute` hands to the screens under `/books/:slug`. */
export interface BookContext {
  book: ProjectOut
  /** Fetch the project again (after a change on another screen or a job event). */
  reload: () => Promise<ProjectOut | null>
}

/** The open book, for the screens under `/books/:slug`. */
export function useBook(): BookContext {
  return useOutletContext<BookContext>()
}
