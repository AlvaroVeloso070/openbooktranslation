import { describe, expect, it } from 'vitest';
import type { GlossaryEntry } from '#lib/api/types.ts';
import { CsvError, csvToGlossary, glossaryToCsv, parseCsv } from './csv.ts';

describe('glossary CSV', () => {
	it('parses a file with a header, quotes, commas and line breaks', () => {
		const text =
			'﻿term,translation,note\r\n' +
			'Fox,Raposa,\r\n' +
			'"Hare, the",Lebre,"says ""hi"""\n' +
			'Wolf,Lobo,"two\nlines"\n';
		expect(csvToGlossary(text)).toEqual([
			{ term: 'Fox', translation: 'Raposa', note: '' },
			{ term: 'Hare, the', translation: 'Lebre', note: 'says "hi"' },
			{ term: 'Wolf', translation: 'Lobo', note: 'two\nlines' }
		]);
	});

	it('accepts files without a header and without notes', () => {
		expect(csvToGlossary('Aesop,Esopo\nGrapes,Uvas')).toEqual([
			{ term: 'Aesop', translation: 'Esopo', note: '' },
			{ term: 'Grapes', translation: 'Uvas', note: '' }
		]);
	});

	it('export round-trips through import', () => {
		const entries: GlossaryEntry[] = [
			{ term: 'Fox', translation: 'Raposa', note: '' },
			{ term: 'Hare, the', translation: 'A "Lebre"', note: 'line one\nline two' },
			{ term: 'Ærøskøbing', translation: 'Ærøskøbing', note: 'place ⟦name⟧' }
		];
		const csv = glossaryToCsv(entries);
		expect(csv.startsWith('term,translation,note\r\n')).toBe(true);
		expect(csvToGlossary(csv)).toEqual(entries);
	});

	it('rejects empty terms, extra columns and unterminated quotes', () => {
		expect(() => csvToGlossary('term,translation\n,Raposa')).toThrow(CsvError);
		expect(() => csvToGlossary('a,b,c,d')).toThrow(/at most 3 columns/);
		expect(() => parseCsv('"open')).toThrow(/quoted cell/);
	});

	it('skips blank lines', () => {
		expect(parseCsv('a,b\n\n,\nc,d\n')).toEqual([
			['a', 'b'],
			['c', 'd']
		]);
	});
});
