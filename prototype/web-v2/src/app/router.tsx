import { createBrowserRouter, Link, useRouteError } from 'react-router'
import { AppShell } from './AppShell'
import { LibraryPage } from '@/features/library/LibraryPage'
import { BookRoute } from '@/features/book/BookRoute'
import { TranslatePage } from '@/features/book/TranslatePage'
import { ReaderPage } from '@/features/preview/ReaderPage'
import { ExportPage } from '@/features/export/ExportPage'
import { ReviewPage } from '@/features/review/ReviewPage'

function RouteError() {
  const error = useRouteError()
  return (
    <div className="grid h-full place-items-center p-10 text-center">
      <div className="max-w-lg">
        <p className="font-book text-xl">Something went wrong on this screen</p>
        <p className="mt-2 font-mono text-xs text-muted-foreground">{error instanceof Error ? error.message : String(error)}</p>
        <Link to="/" className="mt-4 inline-block text-primary underline-offset-4 hover:underline">
          Back to the library
        </Link>
      </div>
    </div>
  )
}

export const router = createBrowserRouter([
  {
    path: '/',
    element: <AppShell />,
    errorElement: <RouteError />,
    children: [
      { index: true, element: <LibraryPage /> },
      {
        path: 'books/:slug',
        element: <BookRoute />,
        children: [
          { index: true, element: <TranslatePage /> },
          { path: 'review', element: <ReviewPage /> },
          { path: 'preview', element: <ReaderPage /> },
          { path: 'export', element: <ExportPage /> },
        ],
      },
    ],
  },
])
