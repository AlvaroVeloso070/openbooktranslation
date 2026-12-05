/** A word-level diff, for the corrections the review pass made (ported from web/src/lib/quality.ts). */
export interface DiffPart {
  kind: 'same' | 'added' | 'removed'
  text: string
}

/** Above this many token pairs the diff is not worth computing: show old and new whole. */
const MAX_DIFF_CELLS = 250_000

function tokens(text: string): string[] {
  return text.split(/(\s+)/).filter((t) => t !== '')
}

/** A word-level diff of `before` → `after` (longest common subsequence of words and spaces). */
export function diffWords(before: string, after: string): DiffPart[] {
  if (before === after) return before ? [{ kind: 'same', text: before }] : []
  const a = tokens(before)
  const b = tokens(after)
  if (a.length * b.length > MAX_DIFF_CELLS) {
    return merge([
      { kind: 'removed', text: before },
      { kind: 'added', text: after },
    ])
  }
  // lengths[i][j]: LCS length of a[i:] and b[j:].
  const lengths = Array.from({ length: a.length + 1 }, () => new Array<number>(b.length + 1).fill(0))
  for (let i = a.length - 1; i >= 0; i--) {
    for (let j = b.length - 1; j >= 0; j--) {
      lengths[i][j] = a[i] === b[j] ? lengths[i + 1][j + 1] + 1 : Math.max(lengths[i + 1][j], lengths[i][j + 1])
    }
  }
  const parts: DiffPart[] = []
  let i = 0
  let j = 0
  while (i < a.length && j < b.length) {
    if (a[i] === b[j]) {
      parts.push({ kind: 'same', text: a[i] })
      i += 1
      j += 1
    } else if (lengths[i + 1][j] >= lengths[i][j + 1]) {
      parts.push({ kind: 'removed', text: a[i] })
      i += 1
    } else {
      parts.push({ kind: 'added', text: b[j] })
      j += 1
    }
  }
  for (; i < a.length; i++) parts.push({ kind: 'removed', text: a[i] })
  for (; j < b.length; j++) parts.push({ kind: 'added', text: b[j] })
  return merge(parts)
}

function merge(parts: DiffPart[]): DiffPart[] {
  const result: DiffPart[] = []
  for (const part of parts) {
    if (!part.text) continue
    const last = result.at(-1)
    if (last && last.kind === part.kind) last.text += part.text
    else result.push({ ...part })
  }
  return result
}
