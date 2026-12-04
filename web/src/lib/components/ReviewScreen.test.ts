import { fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { tick } from 'svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '#lib/api/client.ts';
import type { BlockOut, CheckFilter, FindingOut, InlineSpan, TranslationStatus } from '#lib/api/types.ts';
import { toasts } from '#lib/stores/toasts.svelte.ts';
import { project } from '#lib/testing/fixtures.ts';
import ReviewScreen from './ReviewScreen.svelte';

const mocks = vi.hoisted(() => ({
	blocks: vi.fn(),
	editBlock: vi.fn(),
	retranslate: vi.fn(),
	findings: vi.fn()
}));

vi.mock('#lib/api/client.ts', async (original) => ({
	...(await original<typeof import('#lib/api/client.ts')>()),
	api: mocks
}));

const em: InlineSpan = {
	n: 1,
	tag: '{http://www.w3.org/1999/xhtml}em',
	attrs: {},
	void: false,
	nsmap: {},
	raw: null
};

function block(seq: number, overrides: Partial<BlockOut> = {}): BlockOut {
	return {
		id: `0000-${String(seq).padStart(5, '0')}`,
		document_idx: 0,
		seq,
		kind: 'paragraph',
		locator: `/p[${seq + 1}]`,
		source: `The ⟦1⟧fox⟦/1⟧ ran ${seq}.`,
		spans: [em],
		translation: `A ⟦1⟧raposa⟦/1⟧ correu ${seq}.`,
		status: 'done',
		error: null,
		attempts: 1,
		engine: 'fake',
		model: 'm',
		updated_at: '2026-12-04T10:00:00Z',
		findings: [],
		revision: null,
		...overrides
	};
}

function finding(blockId: string, overrides: Partial<FindingOut> = {}): FindingOut {
	return {
		id: 1,
		block_id: blockId,
		document_idx: 0,
		check: 'glossary',
		severity: 'warning',
		message: "glossary: 'fox' should be translated as 'raposa'",
		created_at: '2026-12-04T10:00:00Z',
		...overrides
	};
}

let stored: BlockOut[];

function serve() {
	mocks.blocks.mockImplementation(
		async (
			_slug: string,
			_idx: number,
			query: {
				status: TranslationStatus | null;
				check?: CheckFilter;
				revised?: boolean;
				offset: number;
				limit: number;
			}
		) => {
			const matching = stored.filter(
				(b) =>
					(!query.status || b.status === query.status) &&
					(!query.check || b.findings.some((f) => query.check === 'any' || f.check === query.check)) &&
					(query.revised === undefined || (b.revision !== null) === query.revised)
			);
			return {
				items: matching.slice(query.offset, query.offset + query.limit),
				total: matching.length,
				offset: query.offset,
				limit: query.limit
			};
		}
	);
}

function setup(pageSize = 200) {
	const refresh = vi.fn(async () => null);
	render(ReviewScreen, { props: { project: project(), refresh, pageSize } });
	return { refresh };
}

const row = (seq: number) => screen.getByRole('row', { name: new RegExp(`^Block ${seq + 1},`) });

beforeEach(() => {
	toasts.clear();
	stored = [block(0), block(1), block(2, { status: 'failed', translation: null, error: 'refused' })];
	serve();
	mocks.findings.mockResolvedValue({
		items: [],
		total: 1,
		offset: 0,
		limit: 1,
		summary: { total: 1, blocks: 1, by_check: { glossary: 1 }, by_severity: { warning: 1 } }
	});
});

afterEach(() => vi.clearAllMocks());

describe('ReviewScreen', () => {
	it('shows the chapter side by side with read-only chips', async () => {
		setup();
		await waitFor(() => expect(screen.getAllByRole('row')).toHaveLength(4));
		expect(mocks.blocks).toHaveBeenCalledWith('three-fables', 0, { status: null, offset: 0, limit: 200 });
		expect(within(row(0)).getByText('raposa')).toBeInTheDocument();
		expect(within(row(2)).getByText('Not translated yet')).toBeInTheDocument();
		expect(within(row(2)).getByText('refused')).toBeInTheDocument();
	});

	it('filters by status and switches chapters', async () => {
		setup();
		await waitFor(() => expect(screen.getAllByRole('row')).toHaveLength(4));
		await fireEvent.click(screen.getByRole('radio', { name: /Failed/ }));
		await waitFor(() => expect(screen.getAllByRole('row')).toHaveLength(2));
		expect(mocks.blocks).toHaveBeenLastCalledWith('three-fables', 0, {
			status: 'failed',
			offset: 0,
			limit: 200
		});

		stored = [];
		await fireEvent.click(screen.getByRole('button', { name: /^Two/ }));
		await waitFor(() => expect(screen.getByText('No failed blocks in this chapter.')).toBeInTheDocument());
		expect(mocks.blocks).toHaveBeenLastCalledWith('three-fables', 1, {
			status: 'failed',
			offset: 0,
			limit: 200
		});
		expect(screen.getByRole('button', { name: /^Two/ })).toHaveAttribute('aria-current', 'true');
	});

	it('loads more blocks in pages', async () => {
		stored = Array.from({ length: 5 }, (_, i) => block(i));
		setup(2);
		await waitFor(() => expect(screen.getAllByRole('row')).toHaveLength(3));
		await fireEvent.click(screen.getByRole('button', { name: 'Load more (3 left)' }));
		await waitFor(() => expect(screen.getAllByRole('row')).toHaveLength(5));
		expect(mocks.blocks).toHaveBeenLastCalledWith('three-fables', 0, { status: null, offset: 2, limit: 2 });
	});

	it('filters by QA finding and by review correction', async () => {
		stored = [
			block(0, { findings: [finding('0000-00000')] }),
			block(1, {
				revision: {
					old_text: 'A ⟦1⟧raposa⟦/1⟧ corria 1.',
					new_text: 'A ⟦1⟧raposa⟦/1⟧ correu 1.',
					job_id: 1,
					engine: 'fake',
					model: 'm',
					created_at: '2026-12-04T10:00:00Z'
				}
			}),
			block(2)
		];
		setup();
		await waitFor(() => expect(screen.getAllByRole('row')).toHaveLength(4));
		expect(mocks.findings).toHaveBeenCalledWith('three-fables', { document: 0, limit: 1 }, { toast: false });
		const select = screen.getByLabelText('Quality');
		await waitFor(() =>
			expect(within(select).getByRole('option', { name: 'Glossary (1)' })).toBeInTheDocument()
		);

		await fireEvent.change(select, { target: { value: 'glossary' } });
		await waitFor(() => expect(screen.getAllByRole('row')).toHaveLength(2));
		expect(mocks.blocks).toHaveBeenLastCalledWith('three-fables', 0, {
			status: null,
			check: 'glossary',
			offset: 0,
			limit: 200
		});
		expect(within(row(0)).getByText('QA 1')).toBeInTheDocument();
		const findings = within(row(0)).getByRole('list', { name: 'Quality findings' });
		expect(findings).toHaveTextContent("Glossary glossary: 'fox' should be translated as 'raposa'");

		await fireEvent.change(select, { target: { value: 'revised' } });
		await waitFor(() => expect(row(1)).toBeInTheDocument());
		expect(screen.getAllByRole('row')).toHaveLength(2);
		expect(mocks.blocks).toHaveBeenLastCalledWith('three-fables', 0, {
			status: null,
			revised: true,
			offset: 0,
			limit: 200
		});
		const diff = within(row(1)).getByLabelText('Changes made by the review');
		expect(diff.querySelector('del')).toHaveTextContent('corria');
		expect(diff.querySelector('ins')).toHaveTextContent('correu');
		expect(within(row(1)).getByText('Corrected by the review')).toBeInTheDocument();

		await fireEvent.change(select, { target: { value: 'untranslated' } });
		await waitFor(() =>
			expect(screen.getByText('No blocks in this chapter match these filters.')).toBeInTheDocument()
		);
	});

	it('shows no counts when the findings cannot be loaded', async () => {
		mocks.findings.mockRejectedValue(new Error('offline'));
		setup();
		await waitFor(() => expect(screen.getAllByRole('row')).toHaveLength(4));
		expect(
			within(screen.getByLabelText('Quality')).getByRole('option', { name: 'Glossary' })
		).toBeInTheDocument();
	});

	it('moves between blocks with j / k and Alt+arrows', async () => {
		setup();
		await waitFor(() => expect(screen.getAllByRole('row')).toHaveLength(4));
		row(0).focus();
		await fireEvent.keyDown(row(0), { key: 'j' });
		await waitFor(() => expect(row(1)).toHaveFocus());
		await fireEvent.keyDown(row(1), { key: 'ArrowDown', altKey: true });
		await waitFor(() => expect(row(2)).toHaveFocus());
		await fireEvent.keyDown(row(2), { key: 'k' });
		await waitFor(() => expect(row(1)).toHaveFocus());
		expect(row(1)).toHaveAttribute('tabindex', '0');
		expect(row(2)).toHaveAttribute('tabindex', '-1');
	});
});

describe('Editing a block', () => {
	async function startEditing(seq = 0) {
		const result = setup();
		await waitFor(() => expect(screen.getAllByRole('row')).toHaveLength(4));
		await fireEvent.click(within(row(seq)).getByRole('button', { name: 'Edit' }));
		const editor = await screen.findByRole('textbox', { name: `Translation of block ${seq + 1}` });
		return { ...result, editor };
	}

	it('saves the edit and offers Undo', async () => {
		mocks.editBlock.mockImplementation(async (_s: string, id: string, text: string) => ({
			...stored.find((b) => b.id === id)!,
			translation: text,
			status: 'edited'
		}));
		const { editor, refresh } = await startEditing();
		expect(editor).toHaveFocus();
		editor.lastChild!.textContent = ' depressa.';
		await fireEvent.input(editor);
		await fireEvent.click(screen.getByRole('button', { name: 'Save' }));
		await waitFor(() =>
			expect(mocks.editBlock).toHaveBeenCalledWith(
				'three-fables',
				'0000-00000',
				'A ⟦1⟧raposa⟦/1⟧ depressa.',
				{ toast: false }
			)
		);
		await waitFor(() => expect(within(row(0)).getByText('Edited')).toBeInTheDocument());
		expect(refresh).toHaveBeenCalled();

		await fireEvent.click(within(row(0)).getByRole('button', { name: 'Undo' }));
		await waitFor(() =>
			expect(mocks.editBlock).toHaveBeenLastCalledWith(
				'three-fables',
				'0000-00000',
				'A ⟦1⟧raposa⟦/1⟧ correu 0.'
			)
		);
		await waitFor(() =>
			expect(within(row(0)).queryByRole('button', { name: 'Undo' })).not.toBeInTheDocument()
		);
	});

	it('disables Save while a formatting marker is missing', async () => {
		const { editor } = await startEditing();
		editor.querySelector('[data-kind="close"]')!.remove();
		await fireEvent.input(editor);
		expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled();
		expect(editor).toHaveAttribute('aria-invalid', 'true');
		expect(editor).toHaveAccessibleDescription(/em/);
		// Ctrl+S does not save either.
		await fireEvent.keyDown(editor, { key: 's', ctrlKey: true });
		expect(mocks.editBlock).not.toHaveBeenCalled();
	});

	it('shows the problems the server finds', async () => {
		mocks.editBlock.mockRejectedValue(
			new ApiError(422, {
				code: 'invalid_placeholders',
				message: 'bad markers',
				problems: [{ kind: 'duplicated', n: 1, message: 'duplicated' }]
			})
		);
		const { editor } = await startEditing();
		await fireEvent.keyDown(editor, { key: 'Enter', ctrlKey: true });
		await waitFor(() => expect(editor).toHaveAttribute('aria-invalid', 'true'));
		expect(editor).toHaveAccessibleDescription(/em/);
		// Still editing, nothing was replaced.
		expect(screen.getByRole('button', { name: 'Save' })).toBeInTheDocument();
	});

	it('Escape cancels the edit', async () => {
		const { editor } = await startEditing();
		await fireEvent.keyDown(editor, { key: 'Escape' });
		await tick();
		expect(screen.queryByRole('textbox')).not.toBeInTheDocument();
		expect(row(0)).toHaveFocus();
	});
});

describe('Retranslating a block', () => {
	it('shows progress, then the new translation with Undo', async () => {
		let finish: (value: unknown) => void = () => undefined;
		mocks.retranslate.mockReturnValue(new Promise((resolve) => (finish = resolve)));
		setup();
		await waitFor(() => expect(screen.getAllByRole('row')).toHaveLength(4));
		await fireEvent.click(within(row(2)).getByRole('button', { name: 'Retranslate' }));
		expect(mocks.retranslate).toHaveBeenCalledWith('three-fables', '0000-00002', false);
		expect(within(row(2)).getByText('Translating again…')).toBeInTheDocument();
		finish({ block: block(2, { translation: 'Nova ⟦1⟧versão⟦/1⟧.' }), job: null });
		await waitFor(() => expect(within(row(2)).getByText('versão')).toBeInTheDocument());
		expect(toasts.items.at(-1)?.message).toBe('Block 3 translated again.');
		// The block had no translation before, so there is nothing to undo.
		expect(within(row(2)).queryByRole('button', { name: 'Undo' })).not.toBeInTheDocument();
	});

	it('asks before replacing a manual edit and forces only when confirmed', async () => {
		stored = [block(0, { status: 'edited', translation: 'Minha ⟦1⟧versão⟦/1⟧.' })];
		mocks.retranslate.mockResolvedValue({ block: block(0), job: null });
		setup();
		await waitFor(() => expect(screen.getAllByRole('row')).toHaveLength(2));

		await fireEvent.click(within(row(0)).getByRole('button', { name: 'Retranslate' }));
		const dialog = await screen.findByRole('dialog', { name: 'Replace your edit?' });
		await fireEvent.click(within(dialog).getByRole('button', { name: 'Keep my edit' }));
		expect(mocks.retranslate).not.toHaveBeenCalled();

		await fireEvent.click(within(row(0)).getByRole('button', { name: 'Retranslate' }));
		await fireEvent.click(
			within(await screen.findByRole('dialog')).getByRole('button', { name: 'Translate again' })
		);
		await waitFor(() => expect(mocks.retranslate).toHaveBeenCalledWith('three-fables', '0000-00000', true));
		await waitFor(() => expect(within(row(0)).getByRole('button', { name: 'Undo' })).toBeInTheDocument());
	});

	it('Alt+R retranslates the active block', async () => {
		mocks.retranslate.mockResolvedValue({ block: block(1, { translation: 'x' }), job: null });
		setup();
		await waitFor(() => expect(screen.getAllByRole('row')).toHaveLength(4));
		row(1).focus();
		await fireEvent.keyDown(row(1), { key: 'r', code: 'KeyR', altKey: true });
		await waitFor(() => expect(mocks.retranslate).toHaveBeenCalledWith('three-fables', '0000-00001', false));
	});
});
