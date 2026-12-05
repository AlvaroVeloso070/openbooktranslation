/** How exports are named (E16): "<file stem><extension>", the stem from the translated title. */
import type { OutputFormat } from '@/lib/api/types'

/** The extension an export of `format` gets after the file stem. */
export function exportExtension(format: OutputFormat): string {
  return format === 'bilingual-epub' ? '.bilingual.epub' : `.${format}`
}
