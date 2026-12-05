import { Outlet, Link, useParams } from 'react-router'
import { useProject } from '@/stores/library'

export function BookRoute() {
  const { slug } = useParams()
  const book = useProject(slug)
  if (!book)
    return (
      <div className="grid h-full place-items-center text-center">
        <div>
          <p className="font-book text-xl">This book is not in your library</p>
          <p className="mt-1.5 text-muted-foreground">
            It may have been removed.{' '}
            <Link to="/" className="text-primary underline-offset-4 hover:underline">
              Back to the library
            </Link>
          </p>
        </div>
      </div>
    )
  return <Outlet />
}
