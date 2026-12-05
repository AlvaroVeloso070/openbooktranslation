/**
 * Blocks of "Fables Retold" for the Review screen, in the shape of `BlockOut`.
 *
 * The text comes from `fables-blocks.json` (written by `scripts/make_sample_epub.py`, the same
 * text as the sample EPUBs). A few blocks are spoiled on purpose so the screen has something to
 * show: one for each quality check, a failed block, corrections by the review pass and edits.
 * Findings are not hand-written: `checkBlock` computes them, as the server's QA stage would.
 */
import type { BlockOut, CheckName, RevisionOut, StatusCounts } from '@/api/types'
import { checkBlock, DEFAULT_RATIO, type CheckOptions, type GlossaryTerm } from '@/lib/checks'
import data from './fables-blocks.json'

export const FABLES_SLUG = 'fables-retold'

export const FABLES_GLOSSARY: GlossaryTerm[] = [
  { term: 'fox', translation: 'raposa' },
  { term: 'hare', translation: 'lebre' },
  { term: 'tortoise', translation: 'tartaruga' },
  { term: 'grasshopper', translation: 'cigarra' },
  { term: 'crow', translation: 'gralha' },
  { term: 'pitcher', translation: 'jarro' },
  { term: 'North Wind', translation: 'Vento Norte' },
]

export const FABLES_CHECKS: CheckOptions = { glossary: FABLES_GLOSSARY, sourceLanguage: 'en', ratio: DEFAULT_RATIO }

const ENGINE = 'claude-subscription'
const MODEL = 'claude-sonnet-5-5'
const HOUR = 3_600_000

export const blockId = (doc: number, seq: number) => `${String(doc).padStart(4, '0')}-${String(seq).padStart(5, '0')}`

interface Spoil {
  translation?: (text: string) => string | null
  status?: BlockOut['status']
  error?: string
  attempts?: number
  /** The text before the review pass corrected it (the current text is the correction). */
  revisedFrom?: string
}

/** What went wrong where, keyed by `doc:seq`. */
const SPOILS: Record<string, Spoil> = {
  // Glossary: the engine picked another word for "fox".
  '0:2': { translation: (t) => t.replace('A raposa', 'A zorra') },
  // Length: the last sentence went missing.
  '1:3': { translation: (t) => t.split('. ').slice(0, 2).join('. ') + '.' },
  // Untranslated: the engine echoed the original.
  '2:3': { translation: () => null },
  // Formatting: the bold "Moral:" lost its markers.
  '4:4': { translation: (t) => t.replace('⟦1⟧', '').replace('⟦/1⟧', '') },
  // Stray markup: an HTML tag leaked into the text.
  '6:2': { translation: (t) => `${t}</p>` },
  // Failed: the engine never answered.
  '5:3': { status: 'failed', error: 'The engine did not answer within 120 seconds (3 attempts).', attempts: 3, translation: () => null },
  // Corrected by the review pass.
  '3:3': {
    revisedFrom:
      'Pouco tempo depois um lobo saiu de verdade da floresta. O menino desceu o morro gritando o mais alto que podia. Os aldeões o ouviram, se olharam e seguiram trabalhando. Ninguém veio, e o lobo comeu todas as ovelhas que quis.',
  },
  '7:4': { revisedFrom: '⟦1⟧Moral:⟦/1⟧ Mais vale pouco em segurança do que muito com preocupação.' },
  // Edited by hand.
  '4:1': {
    status: 'edited',
    translation: (t) => t.replace('passou bem por cima do seu focinho', 'passou correndo bem em cima do focinho dele'),
  },
  '4:3': { status: 'edited' },
}

interface RawBlock {
  kind: string
  source: string
  translation: string
}

const chapters = (data as { chapters: { title: string; blocks: RawBlock[] }[] }).chapters

export const CHAPTER_TITLES: string[] = chapters.map((c) => c.title)

/** The clean translation of every block: what retranslating it gives back. */
const REFERENCE = new Map<string, string>()

let nextFindingId = 1

/** Findings for a block, as `FindingOut`. */
export function findingsFor(block: Pick<BlockOut, 'id' | 'document_idx' | 'source' | 'translation' | 'spans' | 'status'>, at: string): BlockOut['findings'] {
  if (block.status === 'failed') return []
  return checkBlock(block, FABLES_CHECKS).map((f) => ({
    id: nextFindingId++,
    block_id: block.id,
    document_idx: block.document_idx,
    check: f.check,
    severity: f.severity,
    message: f.message,
    created_at: at,
  }))
}

export function fablesBlocks(now = Date.now()): BlockOut[] {
  const strong = (chapterBlocks: RawBlock[], i: number) =>
    chapterBlocks[i].source.startsWith('⟦1⟧') ? [{ n: 1, tag: '{http://www.w3.org/1999/xhtml}strong', attrs: {}, void: false }] : []
  const done = new Date(now - 26 * HOUR).toISOString()
  const reviewed = new Date(now - 25 * HOUR).toISOString()
  const out: BlockOut[] = []
  chapters.forEach((chapter, doc) => {
    chapter.blocks.forEach((raw, seq) => {
      const id = blockId(doc, seq)
      REFERENCE.set(id, raw.translation)
      const spoil = SPOILS[`${doc}:${seq}`] ?? {}
      let translation: string | null = spoil.translation ? spoil.translation(raw.translation) : raw.translation
      if (translation === null && spoil.status !== 'failed') translation = raw.source
      const revision: RevisionOut | null = spoil.revisedFrom
        ? { old_text: spoil.revisedFrom, new_text: raw.translation, job_id: 3, engine: ENGINE, model: MODEL, created_at: reviewed }
        : null
      const block: BlockOut = {
        id,
        document_idx: doc,
        seq,
        kind: raw.kind === 'heading' ? 'heading' : 'paragraph',
        locator: `fable${doc + 1}.xhtml#/${raw.kind === 'heading' ? 'h2' : `p[${seq}]`}`,
        source: raw.source,
        spans: strong(chapter.blocks, seq),
        translation,
        status: spoil.status ?? 'done',
        error: spoil.error ?? null,
        attempts: spoil.attempts ?? 1,
        engine: ENGINE,
        model: MODEL,
        updated_at: spoil.status === 'edited' ? new Date(now - 20 * HOUR).toISOString() : revision ? reviewed : done,
        findings: [],
        revision,
      }
      block.findings = findingsFor(block, reviewed)
      out.push(block)
    })
  })
  return out
}

/** What the engine answers when the block is translated again. */
export function referenceTranslation(id: string): string | undefined {
  return REFERENCE.get(id)
}

/** Status counts per chapter, for the library (`DocumentOut.progress`). */
export function countsByDocument(blocks: readonly BlockOut[], documents: number): StatusCounts[] {
  const counts = Array.from({ length: documents }, () => ({ pending: 0, in_progress: 0, done: 0, failed: 0, edited: 0, total: 0 }))
  for (const b of blocks) {
    const c = counts[b.document_idx]
    c[b.status] += 1
    c.total += 1
  }
  return counts
}

/** Whether the block has a finding nobody marked as fine. */
export function hasFinding(block: BlockOut, dismissed: readonly CheckName[] = []): boolean {
  return block.findings.some((f) => !dismissed.includes(f.check))
}
