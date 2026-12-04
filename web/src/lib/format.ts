/** Display helpers shared by the screens. */
import { languageName } from './languages';

type Tone = 'neutral' | 'accent' | 'ok' | 'warn' | 'danger' | 'edited';

const STATUS: Record<string, [string, Tone]> = {
	// blocks
	pending: ['Pending', 'neutral'],
	in_progress: ['In progress', 'accent'],
	done: ['Translated', 'ok'],
	failed: ['Failed', 'danger'],
	edited: ['Edited', 'edited'],
	// jobs
	running: ['Running', 'accent'],
	paused: ['Paused', 'warn'],
	completed: ['Completed', 'ok'],
	cancelled: ['Cancelled', 'neutral'],
	interrupted: ['Interrupted', 'warn']
};

export function statusText(status: string): string {
	return STATUS[status]?.[0] ?? status;
}

export function statusTone(status: string): Tone {
	return STATUS[status]?.[1] ?? 'neutral';
}

/** How an output format is named in the UI. */
export function formatLabel(format: string): string {
	return format === 'bilingual-epub' ? 'Bilingual EPUB' : format.toUpperCase();
}

export function formatNumber(value: number): string {
	return new Intl.NumberFormat('en').format(value);
}

export function formatBytes(bytes: number): string {
	if (bytes < 1024) return `${bytes} B`;
	if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
	return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

export function formatDateTime(iso: string): string {
	const date = new Date(iso);
	return Number.isNaN(date.getTime())
		? iso
		: date.toLocaleString('en', { dateStyle: 'medium', timeStyle: 'short' });
}

export function formatTime(iso: string): string {
	const date = new Date(iso);
	return Number.isNaN(date.getTime())
		? iso
		: date.toLocaleTimeString('en', { hour: '2-digit', minute: '2-digit' });
}

/** "English → Portuguese (Brazil)"; "Detect → …" for an unknown source. */
export function languagePair(source: string | null | undefined, target: string): string {
	const from = !source || source === 'auto' ? 'Detected language' : languageName(source);
	return `${from} → ${languageName(target)}`;
}

/** A stable hue (0–359) for a string, for the book spines in the library. */
export function hue(text: string): number {
	let hash = 0;
	for (const char of text) hash = (hash * 31 + char.charCodeAt(0)) >>> 0;
	return hash % 360;
}

/** Document index of a block id (`0003-00012` → 3). */
export function blockDocument(blockId: string): number {
	return Number.parseInt(blockId.split('-')[0] ?? '', 10);
}

export function blockNumber(blockId: string): number {
	return Number.parseInt(blockId.split('-')[1] ?? '', 10);
}
