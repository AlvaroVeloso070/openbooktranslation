/**
 * The banners above the progress: rate limit (with the countdown and per-book auto-resume),
 * sign-in needed, paused, failed run, failed paragraphs and "all done".
 */
import { RotateCcw } from 'lucide-react'
import { motion } from 'motion/react'
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Link } from 'react-router'
import { bookPath } from '@/app/routes'
import { Button } from '@/components/ui/button'
import { Switch } from '@/components/ui/switch'
import { formatTime } from '@/lib/format'
import { formatCountdown, startCountdown } from '@/lib/run'
import { cn } from '@/lib/utils'
import { CodeText } from './CodeText'

export type NoticeTone = 'warn' | 'ok' | 'info' | 'danger'

const DOT: Record<NoticeTone, string> = { warn: 'bg-warn', ok: 'bg-ok', info: 'bg-primary', danger: 'bg-destructive' }
const BOX: Record<NoticeTone, string> = {
  warn: 'border-warn/25 bg-warn/[0.07]',
  ok: 'border-ok/25 bg-ok/[0.07]',
  info: 'border-border bg-foreground/[0.03]',
  danger: 'border-destructive/25 bg-destructive/[0.07]',
}

export function Notice({ tone, title, children, action, label }: { tone: NoticeTone; title?: string; children: ReactNode; action?: ReactNode; label: string }) {
  return (
    <motion.div
      layout
      initial={{ opacity: 0, height: 0, marginBottom: 0 }}
      animate={{ opacity: 1, height: 'auto', marginBottom: 24 }}
      exit={{ opacity: 0, height: 0, marginBottom: 0 }}
      transition={{ duration: 0.28, ease: [0.22, 1, 0.36, 1] }}
      className="overflow-hidden"
    >
      <div role="region" aria-label={label} className={cn('flex items-center gap-4 rounded-lg border px-4 py-3 text-[0.9rem]', BOX[tone])}>
        <span className={cn('size-1.5 shrink-0 self-start rounded-full', title ? 'mt-2' : 'mt-[0.55rem]', DOT[tone])} />
        <div className="min-w-0 flex-1 text-foreground/85">
          {title && <p className="font-medium text-foreground/90">{title}</p>}
          {children}
        </div>
        {action && <div className="flex shrink-0 items-center gap-2">{action}</div>}
      </div>
    </motion.div>
  )
}

interface RateLimitProps {
  resumeAfter: string | null
  message: string | null
  autoResume: boolean
  onAutoResume: (on: boolean) => void
  onResume: () => void
  busy: boolean
}

/**
 * Paused by the engine's usage limit: a countdown to `resume_after`. With auto-resume on (kept
 * per book in this browser), the job resumes once when the countdown ends while the screen is open.
 */
export function RateLimitNotice({ resumeAfter, message, autoResume, onAutoResume, onResume, busy }: RateLimitProps) {
  const [left, setLeft] = useState<number | null>(null)
  const auto = useRef(autoResume)
  const resume = useRef(onResume)
  useEffect(() => {
    auto.current = autoResume
    resume.current = onResume
  })

  useEffect(() => {
    if (!resumeAfter) return
    return startCountdown(resumeAfter, setLeft, () => {
      if (auto.current) resume.current()
    })
  }, [resumeAfter])

  const counting = resumeAfter !== null && left !== null && left > 0
  return (
    <Notice
      tone="warn"
      label="Rate limit"
      title="The engine’s usage limit was reached"
      action={
        <>
          {resumeAfter && (
            <label className="flex items-center gap-2 text-[0.85rem] text-muted-foreground">
              <Switch
                size="sm"
                checked={autoResume}
                aria-label="Resume automatically"
                onCheckedChange={(on) => {
                  onAutoResume(on)
                  if (on && left === 0) onResume()
                }}
              />
              Resume automatically
            </label>
          )}
          <Button size="sm" variant="outline" disabled={busy} onClick={onResume}>
            Resume now
          </Button>
        </>
      }
    >
      <p className="text-[0.88rem] text-muted-foreground">
        {counting ? (
          <>
            {autoResume ? 'Translation resumes on its own' : `It can be used again at ${formatTime(resumeAfter)},`} in{' '}
            <span className="font-medium text-foreground tabular" data-testid="countdown">
              {formatCountdown(left)}
            </span>
            .
          </>
        ) : resumeAfter ? (
          'The limit should be lifted now.'
        ) : (
          'The engine did not say when it can be used again. Try resuming in a while.'
        )}
        {message && <span className="text-faint"> ({message})</span>}
      </p>
    </Notice>
  )
}

export function AuthNotice({
  message,
  hint,
  onResume,
  onSettings,
  busy,
}: {
  message: string | null
  hint: string
  onResume: () => void
  onSettings: () => void
  busy: boolean
}) {
  return (
    <Notice
      tone="warn"
      label="Sign-in needed"
      title="Paused: the engine needs you to sign in"
      action={
        <>
          <Button size="sm" variant="ghost" onClick={onSettings}>
            Engine settings
          </Button>
          <Button size="sm" variant="outline" disabled={busy} onClick={onResume}>
            Resume
          </Button>
        </>
      }
    >
      {message && <p className="text-[0.88rem] text-muted-foreground">{message}</p>}
      <p className="mt-1 text-[0.88rem]">
        <CodeText text={hint} />
      </p>
    </Notice>
  )
}

export function FailedNotice({ slug, failed, onRetry, disabled }: { slug: string; failed: number; onRetry: () => void; disabled: boolean }) {
  return (
    <Notice
      tone="warn"
      label="Failed paragraphs"
      action={
        <>
          <Button size="sm" variant="ghost" asChild>
            <Link to={`${bookPath(slug, 'review')}`}>Review</Link>
          </Button>
          <Button size="sm" variant="outline" disabled={disabled} onClick={onRetry}>
            <RotateCcw /> Retry {failed.toLocaleString('en')}
          </Button>
        </>
      }
    >
      <p>
        {failed === 1 ? '1 paragraph' : `${failed.toLocaleString('en')} paragraphs`} could not be translated. They keep the original text until you retry them.
      </p>
    </Notice>
  )
}

export function DoneNotice({ slug }: { slug: string }) {
  return (
    <Notice
      tone="ok"
      label="Translated"
      action={
        <>
          <Button size="sm" variant="ghost" asChild>
            <Link to={bookPath(slug, 'review')}>Review</Link>
          </Button>
          <Button size="sm" variant="outline" asChild>
            <Link to={bookPath(slug, 'preview')}>Preview</Link>
          </Button>
          <Button size="sm" asChild>
            <Link to={bookPath(slug, 'export')}>Export</Link>
          </Button>
        </>
      }
    >
      <p>The whole book is translated. Read it here or export it for your e-reader.</p>
    </Notice>
  )
}
