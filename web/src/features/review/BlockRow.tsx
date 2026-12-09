/**
 * One paragraph of the Review list: the original and the translation side by side, with tags
 * for what needs a look. Selected, it shows the details (findings, failures, corrections, edits)
 * and the actions; editing swaps the translation for the chip editor.
 */
import { AlertTriangle, Check, CircleSlash, Loader2, PenLine, RotateCcw, Sparkles } from 'lucide-react'
import { AnimatePresence, motion } from 'motion/react'
import { memo, useEffect, useRef, useState, type ReactNode } from 'react'
import { Button } from '@/components/ui/button'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Textarea } from '@/components/ui/textarea'
import { useT } from '@/i18n'
import type { BlockOut, FindingOut, PlaceholderProblem, ProjectOut } from '@/lib/api/types'
import { formatRelative } from '@/lib/format'
import { chipLabel, describeProblem, missingPlaceholders, placeholder, stripPlaceholders, validate } from '@/lib/placeholders'
import { CHECK_LABELS, diffWords } from '@/lib/quality'
import { openFindings, worstSeverity } from '@/lib/reviewFilter'
import { cn } from '@/lib/utils'
import { ChipEditor, type ChipEditorHandle } from './ChipEditor'
import { Kbd } from './Kbd'
import { keys } from './keys'
import { RichText } from './RichText'
import type { EngineModels } from './useEngineModels'

/** The longest note the server accepts (E12-7). */
export const NOTE_MAX = 2000

export interface RetranslateRequest {
  note?: string
  model?: string
}

/** What a row can do; one stable object for every row, so rows only render when their block does. */
export interface RowActions {
  select: (id: string) => void
  edit: (id: string) => void
  cancel: () => void
  /** Resolves with the server's problems when it refuses the text, `null` once saved. */
  save: (b: BlockOut, text: string) => Promise<PlaceholderProblem[] | null>
  retranslate: (b: BlockOut, request: RetranslateRequest) => void
  ask: (id: string, open: boolean) => void
  /** Show or hide what the review pass changed in this paragraph. */
  diff: (id: string, show: boolean) => void
  dismiss: (b: BlockOut, f: FindingOut) => void
  undismiss: (b: BlockOut, f: FindingOut) => void
}

interface RowProps {
  book: ProjectOut
  b: BlockOut
  selected: boolean
  editing: boolean
  busy: boolean
  diff: boolean
  asking: boolean
  running: boolean
  engine: EngineModels
  actions: RowActions
}

export const BlockRow = memo(function BlockRow(props: RowProps) {
  const { b, selected, editing, busy, diff, actions } = props
  // A memo'd row: reading the messages here re-renders it when the language changes.
  const t = useT().review.row
  const findings = openFindings(b)
  const severity = b.status === 'failed' ? 'error' : worstSeverity(findings)
  const heading = b.kind === 'heading'
  const text = cn('font-book leading-[1.7]', heading ? 'text-[1.08rem] font-medium' : 'text-[1.01rem]')

  return (
    <article
      id={`block-${b.id}`}
      data-block={b.id}
      onClick={() => !selected && actions.select(b.id)}
      aria-current={selected || undefined}
      aria-label={t.paragraph(b.seq + 1)}
      className={cn(
        'relative -mx-4 grid scroll-mt-14 scroll-mb-12 grid-cols-2 gap-x-12 rounded-[10px] px-4 py-3 transition-[background-color,box-shadow] duration-200',
        selected
          ? 'bg-card shadow-soft ring-1 ring-border'
          : 'cursor-default [contain-intrinsic-size:auto_6rem] [content-visibility:auto] hover:bg-foreground/[0.025]',
      )}
    >
      {(severity || b.status === 'edited') && (
        <span
          aria-hidden
          className={cn(
            'absolute bottom-3.5 left-1 top-3.5 w-[2.5px] rounded-full',
            severity === 'error' ? 'bg-destructive' : severity === 'warning' ? 'bg-warn' : severity === 'info' ? 'bg-faint' : 'bg-primary/60',
          )}
        />
      )}
      <div className={cn(text, 'text-muted-foreground')}>
        <RichText text={b.source} spans={b.spans} />
      </div>
      <div className="min-w-0">
        {editing ? (
          <EditPane b={b} onCancel={actions.cancel} onSave={(t) => actions.save(b, t)} className={text} />
        ) : busy ? (
          <div className={cn(text, 'animate-breathe text-foreground/80')}>
            {b.translation ? <RichText text={b.translation} spans={b.spans} /> : <span className="text-faint">{t.translating}</span>}
          </div>
        ) : b.translation == null ? (
          <p className={cn(text, 'italic text-faint')}>{t.notTranslated}</p>
        ) : diff && b.revision ? (
          <Diff before={b.revision.old_text} after={b.translation} className={text} />
        ) : (
          <div className={cn(text, 'text-foreground')}>
            <RichText text={b.translation} spans={b.spans} />
          </div>
        )}
        {!selected && <Tags b={b} findings={findings} />}
        <AnimatePresence initial={false}>
          {selected && !editing && (
            <motion.div
              key="details"
              initial={{ height: 0, opacity: 0 }}
              animate={{ height: 'auto', opacity: 1 }}
              exit={{ height: 0, opacity: 0 }}
              transition={{ duration: 0.22, ease: [0.22, 1, 0.36, 1] }}
              className="overflow-hidden"
            >
              <Details {...props} findings={findings} />
            </motion.div>
          )}
        </AnimatePresence>
      </div>
    </article>
  )
})

function Tags({ b, findings }: { b: BlockOut; findings: FindingOut[] }) {
  const t = useT().review.row
  const tags: ReactNode[] = []
  if (b.status === 'failed')
    tags.push(
      <span key="failed" className="text-destructive">
        <CircleSlash /> {t.failed}
      </span>,
    )
  for (const f of findings.filter((f, i) => findings.findIndex((g) => g.check === f.check) === i))
    tags.push(
      <span key={f.id} className={f.severity === 'error' ? 'text-destructive' : 'text-warn'}>
        <AlertTriangle /> {CHECK_LABELS[f.check]}
      </span>,
    )
  if (b.revision)
    tags.push(
      <span key="rev" className="text-muted-foreground">
        <Sparkles /> {findings.length > 0 ? t.correctedFlagged : t.corrected}
      </span>,
    )
  if (b.findings.some((f) => f.dismissed && f.dismissal?.by === 'review'))
    tags.push(
      <span key="confirmed" className="text-muted-foreground">
        <Check /> {t.confirmed}
      </span>,
    )
  if (b.status === 'edited')
    tags.push(
      <span key="edit" className="text-primary">
        <PenLine /> {t.edited}
      </span>,
    )
  if (tags.length === 0) return null
  return (
    <div className="mt-1.5 flex flex-wrap gap-x-3 gap-y-1 text-[0.8rem] [&>span]:inline-flex [&>span]:items-center [&>span]:gap-1 [&_svg]:size-3">{tags}</div>
  )
}

function Details(props: RowProps & { findings: FindingOut[] }) {
  const { book, b, findings, busy, diff, running, engine, actions } = props
  const dismissed = b.findings.filter((f) => f.dismissed)
  const messages = useT()
  const t = messages.review.row
  return (
    <div className="mt-3 space-y-2 border-t border-border/70 pt-3 text-[0.88rem]">
      {b.status === 'failed' && (
        <Note icon={<CircleSlash className="text-destructive" />} label={t.notTranslated}>
          {b.error}
        </Note>
      )}
      {findings.map((f) => (
        <Note
          key={f.id}
          icon={<AlertTriangle className={f.severity === 'error' ? 'text-destructive' : 'text-warn'} />}
          label={CHECK_LABELS[f.check]}
          action={
            <Button variant="ghost" size="xs" onClick={() => actions.dismiss(b, f)}>
              {t.markAsFine}
            </Button>
          }
        >
          {f.message}
        </Note>
      ))}
      {dismissed.map((f) => {
        const review = f.dismissal?.by === 'review' ? f.dismissal : null
        return (
          <Note
            key={f.id}
            icon={review ? <Sparkles className="text-muted-foreground" /> : <Check className="text-faint" />}
            label={review ? t.markedAsFineByReview(CHECK_LABELS[f.check]) : t.markedAsFine(CHECK_LABELS[f.check])}
            muted
            action={
              <Button variant="ghost" size="xs" onClick={() => actions.undismiss(b, f)}>
                {messages.review.undo}
              </Button>
            }
          >
            {f.message}
            {review && (
              <>
                {review.reason && <span className="mt-0.5 block italic text-foreground/80">{review.reason}</span>}
                <span className="mt-0.5 block text-[0.8rem] text-faint">
                  {[review.engine && engine.engineName(review.engine), review.model && engine.modelName(review.model), formatRelative(review.created_at)]
                    .filter(Boolean)
                    .join(' · ')}
                </span>
              </>
            )}
          </Note>
        )
      })}
      {b.revision && (
        <Note
          icon={<Sparkles className="text-muted-foreground" />}
          label={findings.length > 0 ? t.correctedByReviewFlagged : t.correctedByReview}
          action={
            <Button variant="ghost" size="xs" onClick={() => actions.diff(b.id, !diff)} aria-pressed={diff}>
              {diff ? t.hideChanges : t.showChanges}
            </Button>
          }
        >
          {formatRelative(b.revision.created_at)}
        </Note>
      )}
      {b.status === 'edited' && (
        <Note icon={<PenLine className="text-primary" />} label={t.editedByYou}>
          {b.updated_at ? formatRelative(b.updated_at) : null}
        </Note>
      )}

      <div className="flex items-center gap-1.5 pt-1.5">
        <Button size="sm" variant={b.status === 'failed' ? 'outline' : 'secondary'} onClick={() => actions.edit(b.id)} disabled={busy}>
          <PenLine /> {t.edit} <Kbd className="ml-1 bg-transparent">↵</Kbd>
        </Button>
        <RetranslateButton {...props} />
        <span className="ml-auto truncate text-[0.8rem] text-faint">
          {busy
            ? t.translating
            : running
              ? t.pauseToRetranslate
              : `${engine.engineName(b.engine ?? book.engine.id)} · ${engine.modelName(b.model ?? book.engine.model)}`}
        </span>
      </div>
    </div>
  )
}

function Note({ icon, label, action, muted, children }: { icon: ReactNode; label: string; action?: ReactNode; muted?: boolean; children?: ReactNode }) {
  return (
    <div className="flex items-start gap-2.5">
      <span className="mt-[3px] [&_svg]:size-3.5">{icon}</span>
      <p className="min-w-0 flex-1 leading-snug">
        <span className={cn('font-medium', muted ? 'text-muted-foreground' : 'text-foreground/90')}>{label}</span>
        {children && <span className="text-muted-foreground"> · {children}</span>}
      </p>
      {action && <span className="-my-0.5 shrink-0">{action}</span>}
    </div>
  )
}

/** The book's model in the select: the engine's own list, plus the book's model if it is not in it. */
const SAME_MODEL = '__book__'

function RetranslateButton({ book, b, busy, asking, running, engine, actions }: RowProps) {
  const [note, setNote] = useState('')
  const [model, setModel] = useState(SAME_MODEL)
  const failed = b.status === 'failed'
  const edited = b.status === 'edited'
  const others = engine.models.filter((m) => m.id !== book.engine.model)
  const messages = useT()
  const t = messages.review.row
  return (
    <Popover open={asking} onOpenChange={(open) => actions.ask(b.id, open)}>
      <PopoverTrigger asChild>
        <Button size="sm" variant={failed ? 'default' : 'ghost'} disabled={busy || running}>
          {busy ? <Loader2 className="animate-spin" /> : <RotateCcw />} {failed ? t.translateAgain : t.retranslate}
          <Kbd className={cn('ml-1', failed ? 'bg-primary-foreground/15 text-primary-foreground' : 'bg-transparent')}>{keys.retranslate}</Kbd>
        </Button>
      </PopoverTrigger>
      <PopoverContent align="start" className="w-80 p-3">
        <form
          aria-label={t.retranslate}
          onSubmit={(e) => {
            e.preventDefault()
            actions.retranslate(b, { note: note.trim() || undefined, model: model === SAME_MODEL ? undefined : model })
            setNote('')
            setModel(SAME_MODEL)
          }}
        >
          <label htmlFor={`note-${b.id}`} className="text-[0.88rem] font-medium">
            {t.noteForEngine}
          </label>
          <Textarea
            id={`note-${b.id}`}
            autoFocus
            value={note}
            maxLength={NOTE_MAX}
            onChange={(e) => setNote(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) e.currentTarget.form?.requestSubmit()
            }}
            placeholder={t.notePlaceholder}
            className="mt-1.5 min-h-16 text-[0.88rem]"
          />
          {others.length > 0 && (
            <div className="mt-2.5 flex items-center gap-2">
              <label id={`model-${b.id}`} className="shrink-0 text-[0.85rem] text-muted-foreground">
                {t.model}
              </label>
              <Select value={model} onValueChange={setModel}>
                <SelectTrigger size="sm" aria-labelledby={`model-${b.id}`} className="min-w-0 flex-1">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value={SAME_MODEL}>{t.booksModel(engine.modelName(book.engine.model))}</SelectItem>
                  {others.map((m) => (
                    <SelectItem key={m.id} value={m.id}>
                      {m.display_name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          )}
          {engine.reason && <p className="mt-2 text-[0.8rem] text-faint">{engine.reason}</p>}
          {edited && <p className="mt-2 text-[0.82rem] text-warn">{t.replacesEdit}</p>}
          <div className="mt-3 flex justify-end gap-1.5">
            <Button type="button" variant="ghost" size="sm" onClick={() => actions.ask(b.id, false)}>
              {messages.common.cancel}
            </Button>
            <Button type="submit" size="sm">
              {edited ? t.replaceMyEdit : t.retranslate}
            </Button>
          </div>
        </form>
      </PopoverContent>
    </Popover>
  )
}

function EditPane({
  b,
  onCancel,
  onSave,
  className,
}: {
  b: BlockOut
  onCancel: () => void
  onSave: (text: string) => Promise<PlaceholderProblem[] | null>
  className: string
}) {
  const initial = b.translation ?? b.source
  const [draft, setDraft] = useState(initial)
  const [refused, setRefused] = useState<PlaceholderProblem[]>([])
  const [saving, setSaving] = useState(false)
  const editor = useRef<ChipEditorHandle>(null)
  const messages = useT()
  const t = messages.review.row
  const problems = validate(draft, b.spans)
  const missing = missingPlaceholders(draft, b.spans)
  // Missing markers get their own row with buttons; other problems (and the server's) are listed once each.
  const others = [...new Set([...problems.filter((pr) => pr.kind !== 'missing'), ...refused].map((pr) => describeProblem(pr, b.spans)))]
  const unchanged = draft === b.translation
  const blocked = problems.length > 0 || unchanged || !draft.trim() || saving
  const save = async () => {
    if (blocked) return
    setSaving(true)
    const result = await onSave(draft)
    // Saved: the row leaves edit mode. Refused: show why and stay.
    if (result) {
      setRefused(result)
      setSaving(false)
    }
  }
  useEffect(() => editor.current?.focus(), [])
  const invalid = problems.length > 0 || refused.length > 0
  return (
    <div>
      <div className={cn('-mx-2.5 -my-1.5 rounded-lg bg-background px-2.5 py-1.5 ring-1 ring-ring/70 ring-offset-0', invalid && 'ring-destructive/70')}>
        <ChipEditor
          ref={editor}
          value={initial}
          spans={b.spans}
          label={t.translationLabel}
          describedBy={invalid ? `problems-${b.id}` : undefined}
          invalid={invalid}
          onChange={(text) => {
            setDraft(text)
            setRefused([])
          }}
          onSubmit={() => void save()}
          onCancel={onCancel}
          className={className}
        />
      </div>
      {b.translation == null && <p className="mt-3 text-[0.82rem] text-faint">{t.fromOriginal}</p>}
      <div id={`problems-${b.id}`}>
        <AnimatePresence initial={false}>
          {missing.length > 0 && (
            <motion.div
              key="missing"
              initial={{ height: 0, opacity: 0 }}
              animate={{ height: 'auto', opacity: 1 }}
              exit={{ height: 0, opacity: 0 }}
              className="overflow-hidden"
            >
              <p className="flex flex-wrap items-center gap-x-1 gap-y-1.5 pt-3 text-[0.85rem] text-destructive">
                <span className="mr-1">{t.missingFormatting}</span>
                <span className="inline-flex gap-1 text-[1.2rem]">
                  {missing.map((m) => {
                    const label = chipLabel(m.kind, m.n, b.spans)
                    return (
                      <button
                        key={`${m.kind}${m.n}`}
                        type="button"
                        title={label.title}
                        aria-label={t.insert(label.description)}
                        onMouseDown={(e) => e.preventDefault()}
                        onClick={() => editor.current?.insert(placeholder(m.kind, m.n))}
                        className={cn('chip', `chip-${m.kind}`)}
                      >
                        {label.text}
                      </button>
                    )
                  })}
                </span>
              </p>
            </motion.div>
          )}
          {others.length > 0 && (
            <motion.ul
              key="others"
              initial={{ height: 0, opacity: 0 }}
              animate={{ height: 'auto', opacity: 1 }}
              exit={{ height: 0, opacity: 0 }}
              className="overflow-hidden text-[0.85rem] text-destructive"
              aria-label={t.problems}
            >
              {others.map((text) => (
                <li key={text} className="pt-2">
                  {text}
                </li>
              ))}
            </motion.ul>
          )}
        </AnimatePresence>
      </div>
      <div className="mt-3 flex items-center gap-1.5">
        <span className="mr-auto text-[0.8rem] text-faint">{b.spans.length > 0 ? t.chipsHint : t.plainText}</span>
        <Button variant="ghost" size="sm" onClick={onCancel}>
          {messages.common.cancel} <Kbd className="ml-1 bg-transparent">esc</Kbd>
        </Button>
        <Button size="sm" onClick={() => void save()} disabled={blocked}>
          {saving && <Loader2 className="animate-spin" />} {messages.common.save}{' '}
          <Kbd className="ml-1 bg-primary-foreground/15 text-primary-foreground">{keys.save}</Kbd>
        </Button>
      </div>
    </div>
  )
}

/** What changed since the translation the review pass corrected: removed words struck, added ones marked. */
function Diff({ before, after, className }: { before: string; after: string; className: string }) {
  const parts = diffWords(stripPlaceholders(before), stripPlaceholders(after))
  return (
    <p className={cn(className, 'text-foreground')} data-diff>
      {parts.map((part, i) =>
        part.kind === 'same' ? (
          <span key={i}>{part.text}</span>
        ) : part.kind === 'removed' ? (
          <del key={i} className="mx-px rounded-[3px] bg-destructive/12 box-decoration-clone px-[2px] text-destructive/90 decoration-destructive/40">
            {part.text}
          </del>
        ) : (
          <ins key={i} className="mx-px rounded-[3px] bg-ok/10 box-decoration-clone px-[2px] text-ok no-underline">
            {part.text}
          </ins>
        ),
      )}
    </p>
  )
}
