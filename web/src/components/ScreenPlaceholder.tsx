/**
 * TEMPORARY (E13 phase 1): stands in for a book screen that a later story builds. Delete it once
 * every book screen is in place.
 */
import { Construction } from 'lucide-react'
import { Toolbar } from '@/components/Toolbar'
import { useBook } from '@/features/book/useBook'

export function ScreenPlaceholder({ title, story }: { title: string; story: string }) {
  const { book } = useBook()
  return (
    <>
      <Toolbar title={title} subtitle={book.title} />
      <div className="grid flex-1 place-items-center p-10 text-center" data-placeholder={story}>
        <div className="max-w-sm">
          <Construction className="mx-auto size-8 text-faint" strokeWidth={1.4} />
          <p className="mt-3 font-book text-lg text-foreground/85">This screen is not built yet</p>
          <p className="mt-1 text-sm text-muted-foreground">It comes with story {story} of the new interface.</p>
        </div>
      </div>
    </>
  )
}
