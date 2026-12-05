import { Loader2 } from 'lucide-react'
import { lazy, Suspense, type ComponentType } from 'react'

/**
 * A screen that loads on first use, in its own chunk: the shell stays on screen, with a spinner
 * where the screen goes until its code has arrived.
 *
 *     const ReviewPage = lazyPage(() => import('@/features/review/ReviewPage').then((m) => m.ReviewPage), 'Loading the review')
 */
export function lazyPage(load: () => Promise<ComponentType>, label: string): ComponentType {
  const Page = lazy(() => load().then((Component) => ({ default: Component })))
  return function LazyPage() {
    return (
      <Suspense
        fallback={
          <div className="grid h-full place-items-center text-muted-foreground" role="status">
            <Loader2 className="size-5 animate-spin" aria-label={label} />
          </div>
        }
      >
        <Page />
      </Suspense>
    )
  }
}
