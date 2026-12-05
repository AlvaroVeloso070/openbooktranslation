/**
 * The app's routes. A book's screens live under `/books/:slug` (see `routes.ts` for the paths):
 * `BookRoute` loads the project and hands it to them through `useBook()`. To add a screen, add
 * its page under `src/features/<name>/` and a child route here (and, for a book screen, an entry
 * in `BOOK_SECTIONS`).
 */
import { createBrowserRouter, type RouteObject } from 'react-router'
import { BookRoute } from '@/features/book/BookRoute'
import { ExportPage } from '@/features/export/ExportPage'
import { LibraryPage } from '@/features/library/LibraryPage'
import { LazyPreviewPage as PreviewPage } from '@/features/preview/LazyPreviewPage'
import { ReviewPage } from '@/features/review/ReviewPage'
import { TranslatePage } from '@/features/translate/TranslatePage'
import { AppShell } from './AppShell'
import { NotFound, RouteError } from './RouteError'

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
