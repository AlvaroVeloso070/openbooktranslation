import { Loader2 } from 'lucide-react'
import { lazy, Suspense } from 'react'

// The reader (and foliate-js with it) loads only when a book's preview opens.
const PreviewPage = lazy(() => import('./PreviewPage').then((m) => ({ default: m.PreviewPage })))

/** The Preview route: the reader, loaded on first use. */
export function LazyPreviewPage() {
  return (
    <Suspense
      fallback={
        <div className="grid h-full place-items-center text-muted-foreground" role="status">
          <Loader2 className="size-5 animate-spin" aria-label="Loading the preview" />
        </div>
      }
    >
      <PreviewPage />
    </Suspense>
  )
}
