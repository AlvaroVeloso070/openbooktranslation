/**
 * The app's routes. A book's screens live under `/books/:slug` (see `routes.ts` for the paths):
 * `BookRoute` loads the project and hands it to them through `useBook()`. To add a screen, add
 * its page under `src/features/<name>/` and a child route here (and, for a book screen, an entry
 * in `BOOK_SECTIONS`).
 */
import { createBrowserRouter, type RouteObject } from 'react-router'
import { BookRoute } from '@/features/book/BookRoute'
import { LibraryPage } from '@/features/library/LibraryPage'
import { AppShell } from './AppShell'
import { lazyPage } from './lazyPage'
import { NotFound, RouteError } from './RouteError'

// The library is the first screen; a book's screens load on first use, each in its own chunk
// (the reader brings foliate-js along).
const TranslatePage = lazyPage(
  () => import('@/features/translate/TranslatePage').then((m) => m.TranslatePage),
  (t) => t.shell.loading.book,
)
const ReviewPage = lazyPage(
  () => import('@/features/review/ReviewPage').then((m) => m.ReviewPage),
  (t) => t.shell.loading.review,
)
const PreviewPage = lazyPage(
  () => import('@/features/preview/PreviewPage').then((m) => m.PreviewPage),
  (t) => t.shell.loading.preview,
)
const ExportPage = lazyPage(
  () => import('@/features/export/ExportPage').then((m) => m.ExportPage),
  (t) => t.shell.loading.export,
)

export const routes: RouteObject[] = [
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
          { path: 'preview', element: <PreviewPage /> },
          { path: 'export', element: <ExportPage /> },
        ],
      },
      { path: '*', element: <NotFound /> },
    ],
  },
]

export const createRouter = () => createBrowserRouter(routes)
