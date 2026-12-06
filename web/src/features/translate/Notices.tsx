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
import { useT } from '@/i18n'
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
  // Also re-renders the countdown and the time in the current language.
  const t = useT().translate.notices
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
      label={t.rateLimit}
      title={t.rateLimitTitle}
      action={
        <>
          {resumeAfter && (
            <label className="flex items-center gap-2 text-[0.85rem] text-muted-foreground">
              <Switch
                size="sm"
                checked={autoResume}
                aria-label={t.resumeAutomatically}
                onCheckedChange={(on) => {
                  onAutoResume(on)
                  if (on && left === 0) onResume()
                }}
              />
              {t.resumeAutomatically}
            </label>
          )}
          <Button size="sm" variant="outline" disabled={busy} onClick={onResume}>
            {t.resumeNow}
          </Button>
        </>
      }
    >
      <p className="text-[0.88rem] text-muted-foreground">
        {counting ? (
          <>
            {autoResume ? t.resumesOnItsOwnIn : t.usableAgainAtIn(formatTime(resumeAfter))}{' '}
            <span className="font-medium text-foreground tabular" data-testid="countdown">
              {formatCountdown(left)}
            </span>
            .
          </>
        ) : resumeAfter ? (
          t.liftedNow
        ) : (
          t.noResumeTime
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
  const t = useT().translate
  return (
    <Notice
      tone="warn"
      label={t.notices.signInNeeded}
      title={t.notices.signInTitle}
      action={
        <>
          <Button size="sm" variant="ghost" onClick={onSettings}>
            {t.notices.engineSettings}
          </Button>
          <Button size="sm" variant="outline" disabled={busy} onClick={onResume}>
            {t.resume}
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
  const t = useT().translate.notices
  return (
    <Notice
      tone="warn"
      label={t.failedParagraphs}
      action={
        <>
          <Button size="sm" variant="ghost" asChild>
            <Link to={`${bookPath(slug, 'review')}`}>{t.review}</Link>
          </Button>
          <Button size="sm" variant="outline" disabled={disabled} onClick={onRetry}>
            <RotateCcw /> {t.retryCount(failed)}
          </Button>
        </>
      }
    >
      <p>{t.failedBody(failed)}</p>
    </Notice>
  )
}

export function DoneNotice({ slug }: { slug: string }) {
  const t = useT().translate.notices
  return (
    <Notice
      tone="ok"
      label={t.translated}
      action={
        <>
          <Button size="sm" variant="ghost" asChild>
            <Link to={bookPath(slug, 'review')}>{t.review}</Link>
          </Button>
          <Button size="sm" variant="outline" asChild>
            <Link to={bookPath(slug, 'preview')}>{t.preview}</Link>
          </Button>
          <Button size="sm" asChild>
            <Link to={bookPath(slug, 'export')}>{t.export}</Link>
          </Button>
        </>
      }
    >
      <p>{t.doneBody}</p>
    </Notice>
  )
}
