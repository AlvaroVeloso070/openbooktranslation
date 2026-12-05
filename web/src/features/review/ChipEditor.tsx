/**
 * Inline editor for a translation with formatting markers (a port of the MVP's ChipEditor).
 * Markers are non-editable chips that show the markup they stand for on hover; the text around
 * them is edited freely. Chips move by drag and drop or cut and paste; Backspace or Delete next to
 * a chip removes it whole. ⌘/Ctrl+Enter saves, Esc cancels.
 */
import { useEffect, useImperativeHandle, useLayoutEffect, useRef, type ClipboardEvent, type Ref } from 'react'
import { toast } from 'sonner'
import type { InlineSpan } from '@/lib/api/types'
import { CHIP_MIME, deleteAdjacentChip, insertText, isChip, moveChip, rangeAtPoint, rangeText, readText, render } from '@/lib/chipEditor'
import { cn } from '@/lib/utils'

export interface ChipEditorHandle {
  focus: () => void
  /** Insert encoded text (e.g. a placeholder) where the caret was last. */
  insert: (text: string) => void
}

interface Props {
  /** The encoded text to start from. */
  value: string
  spans: readonly InlineSpan[]
  label: string
  describedBy?: string
  invalid?: boolean
  onChange?: (text: string) => void
  onSubmit?: () => void
  onCancel?: () => void
  className?: string
  ref?: Ref<ChipEditorHandle>
}

export function ChipEditor({ value, spans, label, describedBy, invalid, onChange, onSubmit, onCancel, className, ref }: Props) {
  const el = useRef<HTMLDivElement>(null)
  const current = useRef<string | null>(null)
  const dragged = useRef<HTMLElement | null>(null)
  /** Where the caret was last inside the editor, for `insert` (clicking a button moves focus). */
  const caret = useRef<Range | null>(null)

  useEffect(() => {
    const node = el.current!
    const doc = node.ownerDocument
    const remember = () => {
      const selection = doc.getSelection()
      if (selection && selection.rangeCount > 0 && node.contains(selection.getRangeAt(0).commonAncestorContainer))
        caret.current = selection.getRangeAt(0).cloneRange()
    }
    doc.addEventListener('selectionchange', remember)
    return () => doc.removeEventListener('selectionchange', remember)
  }, [])

  useLayoutEffect(() => {
    const node = el.current!
    if (value !== current.current) {
      render(node, value, spans)
      current.current = readText(node)
    }
  }, [value, spans])

  const changed = () => {
    current.current = readText(el.current!)
    onChange?.(current.current)
  }

  useImperativeHandle(ref, () => ({
    focus: () => {
      const node = el.current!
      node.focus()
      const selection = node.ownerDocument.getSelection()
      const range = node.ownerDocument.createRange()
      range.selectNodeContents(node)
      range.collapse(false)
      selection?.removeAllRanges()
      selection?.addRange(range)
    },
    insert: (text) => {
      const node = el.current!
      let range = caret.current
      if (!range || !node.contains(range.startContainer)) {
        range = node.ownerDocument.createRange()
        range.selectNodeContents(node)
        range.collapse(false)
      }
      insertText(node, range, text, spans)
      node.focus()
      const selection = node.ownerDocument.getSelection()
      selection?.removeAllRanges()
      selection?.addRange(range)
      changed()
    },
  }))

  // Plain text only: no bold or italic shortcuts, no new paragraphs. React's onBeforeInput does
  // not carry `inputType`, so listen to the native event.
  useEffect(() => {
    const node = el.current!
    const block = (event: InputEvent) => {
      if (event.inputType.startsWith('format') || event.inputType === 'insertParagraph' || event.inputType === 'insertLineBreak') event.preventDefault()
    }
    node.addEventListener('beforeinput', block)
    return () => node.removeEventListener('beforeinput', block)
  }, [])

  const selectionRange = (): Range | null => {
    const node = el.current!
    const selection = node.ownerDocument.getSelection()
    if (!selection || selection.rangeCount === 0) return null
    const range = selection.getRangeAt(0)
    return node.contains(range.commonAncestorContainer) ? range : null
  }

  const copy = (event: ClipboardEvent, cut: boolean) => {
    const range = selectionRange()
    if (!range || range.collapsed) return
    event.preventDefault()
    const text = rangeText(el.current!, range)
    event.clipboardData.setData('text/plain', text)
    event.clipboardData.setData(CHIP_MIME, text)
    if (cut) {
      insertText(el.current!, range, '', spans)
      changed()
    }
  }

  return (
    <div
      ref={el}
      contentEditable
      suppressContentEditableWarning
      role="textbox"
      tabIndex={0}
      aria-multiline="false"
      aria-label={label}
      aria-describedby={describedBy}
      aria-invalid={invalid || undefined}
      spellCheck
      className={cn('chip-editor', className)}
      onKeyDown={(event) => {
        if (event.key === 'Enter') {
          event.preventDefault()
          if (event.metaKey || event.ctrlKey) onSubmit?.()
          return
        }
        if (event.key === 'Escape') {
          event.preventDefault()
          onCancel?.()
          return
        }
        if ((event.key === 'Backspace' || event.key === 'Delete') && !event.altKey) {
          const direction = event.key === 'Backspace' ? 'backward' : 'forward'
          if (deleteAdjacentChip(el.current!, el.current!.ownerDocument.getSelection(), direction)) {
            event.preventDefault()
            changed()
          }
        }
      }}
      onInput={changed}
      onCopy={(e) => copy(e, false)}
      onCut={(e) => copy(e, true)}
      onPaste={(event) => {
        const range = selectionRange()
        if (!range) return
        event.preventDefault()
        const text = event.clipboardData.getData(CHIP_MIME) || event.clipboardData.getData('text/plain')
        insertText(el.current!, range, text, spans)
        const selection = el.current!.ownerDocument.getSelection()
        selection?.removeAllRanges()
        selection?.addRange(range)
        changed()
      }}
      onDragStart={(event) => {
        const target = event.target as Node
        if (!isChip(target)) {
          event.preventDefault()
          return
        }
        dragged.current = target
        target.classList.add('dragging')
        const range = el.current!.ownerDocument.createRange()
        range.selectNode(target)
        event.dataTransfer.setData(CHIP_MIME, rangeText(el.current!, range))
        event.dataTransfer.effectAllowed = 'move'
      }}
      onDragOver={(event) => {
        if (!dragged.current) return
        event.preventDefault()
        event.dataTransfer.dropEffect = 'move'
      }}
      onDrop={(event) => {
        event.preventDefault()
        const chip = dragged.current
        dragged.current = null
        chip?.classList.remove('dragging')
        if (!chip) return
        const target = rangeAtPoint(el.current!.ownerDocument, event.clientX, event.clientY)
        if (!target) return
        const result = moveChip(el.current!, chip, target)
        if (result === 'rejected') toast.error('That move would make two formatting spans overlap, so it was undone.')
        else if (result === 'moved') changed()
      }}
      onDragEnd={() => {
        dragged.current?.classList.remove('dragging')
        dragged.current = null
      }}
    />
  )
}
