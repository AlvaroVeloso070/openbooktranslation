import { fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '#lib/api/client.ts';
import type { GlossaryEntry, PipelineConfig, PresetOut } from '#lib/api/types.ts';
import { csvToGlossary } from '#lib/csv.ts';
import { app } from '#lib/stores/app.svelte.ts';
import { toasts } from '#lib/stores/toasts.svelte.ts';
import { config, project } from '#lib/testing/fixtures.ts';
import ConfigForm from './ConfigForm.svelte';

const mocks = vi.hoisted(() => ({
	pipeline: vi.fn(),
	glossary: vi.fn(),
	presets: vi.fn(),
	savePipeline: vi.fn(),
	saveGlossary: vi.fn(),
	engines: vi.fn(),
	health: vi.fn(),
	engineHealth: vi.fn()
}));

vi.mock('#lib/api/client.ts', async (original) => ({
	...(await original<typeof import('#lib/api/client.ts')>()),
	api: mocks
}));

const fast: PresetOut = {
	name: 'fast',
	config: {
		version: 1,
		engine: { id: 'claude-subscription', model: 'claude-opus-5-5', effort: 'low', concurrency: 1 },
		stages: {
			analyze: { enabled: false },
			translate: { chunk_tokens: 2000, max_retries: 2, context: { previous_blocks: 3 }, style_prompt: '' },
			review: { enabled: false, llm_pass: false }
		},
		output: { format: 'epub' },
		segmentation: { skip_selectors: [] }
	}
};

let saved: PipelineConfig;
let savedGlossary: GlossaryEntry[];

beforeEach(() => {
	toasts.clear();
	saved = config();
	savedGlossary = [{ term: 'Fox', translation: 'Raposa', note: '' }];
	mocks.pipeline.mockImplementation(async () => structuredClone(saved));
	mocks.glossary.mockImplementation(async () => ({ entries: structuredClone(savedGlossary) }));
	mocks.presets.mockResolvedValue([fast]);
	mocks.savePipeline.mockImplementation(async (_slug: string, c: PipelineConfig) => c);
	mocks.saveGlossary.mockImplementation(async (_slug: string, entries: GlossaryEntry[]) => ({ entries }));
	app.engines = [
		{
			id: 'claude-subscription',
			display_name: 'Claude (your subscription)',
			subscription_based: true,
			setup_hint: 'Run `claude`, then `/login`.',
			capabilities: {
				structured_output: false,
				reports_usage: true,
				supports_effort: true,
				subscription_based: true
			}
		},
		{
			id: 'fake',
			display_name: 'Fake (testing)',
			subscription_based: false,
			setup_hint: 'No setup needed.',
			capabilities: {
				structured_output: true,
				reports_usage: true,
				supports_effort: false,
				subscription_based: false
			}
		}
	];
	app.health = { status: 'ok', version: '0.1.0', engine_override: null };
});

afterEach(() => {
	vi.clearAllMocks();
});

async function setup() {
	const onsaved = vi.fn();
	const result = render(ConfigForm, { props: { project: project(), onsaved } });
	await screen.findByRole('heading', { name: 'Languages' });
	return { ...result, onsaved };
}

describe('ConfigForm', () => {
	it('loads the settings into the form', async () => {
		await setup();
		expect(screen.getByLabelText('Translate into')).toHaveValue('pt-BR');
		expect(screen.getByLabelText('Chunk size (tokens)')).toHaveValue(1500);
		expect(screen.getByLabelText('Style instructions')).toHaveValue('archaic');
		expect(screen.getByRole('radio', { name: /Claude \(your subscription\)/ })).toBeChecked();
		expect(screen.getByText('claude', { selector: 'code' })).toBeInTheDocument();
		expect(screen.getByText('All changes saved.')).toBeInTheDocument();
	});

	it('maps server validation errors to their fields', async () => {
		await setup();
		mocks.savePipeline.mockRejectedValueOnce(
			new ApiError(422, {
				code: 'validation_error',
				message: 'invalid',
				fields: [
					{
						path: 'stages.translate.chunk_tokens',
						message: 'Input should be greater than or equal to 1',
						type: 'greater_than_equal'
					},
					{ path: 'stages.review.llm_pass', message: 'Input should be a valid boolean', type: 'bool_type' }
				]
			})
		);
		await fireEvent.input(screen.getByLabelText('Chunk size (tokens)'), { target: { value: '0' } });
		await fireEvent.click(screen.getByRole('button', { name: 'Save settings' }));

		const input = screen.getByLabelText('Chunk size (tokens)');
		await waitFor(() => expect(input).toHaveAttribute('aria-invalid', 'true'));
		expect(input).toHaveAccessibleDescription(/greater than or equal to 1/);
		expect(input).toHaveFocus();
		// An error for a field the form does not show is listed below the form.
		expect(screen.getByText(/stages.review.llm_pass: Input should be a valid boolean/)).toBeInTheDocument();
		expect(toasts.items[0].message).toMatch(/need fixing/);
		expect(mocks.saveGlossary).not.toHaveBeenCalled();
	});

	it('maps glossary errors to the glossary cells', async () => {
		await setup();
		mocks.saveGlossary.mockRejectedValueOnce(
			new ApiError(422, {
				code: 'validation_error',
				message: 'duplicate',
				fields: [{ path: 'entries.0.term', message: "duplicate term 'Fox'", type: 'value_error' }]
			})
		);
		await fireEvent.input(screen.getByLabelText('Translation 1'), { target: { value: 'Raposinha' } });
		await fireEvent.click(screen.getByRole('button', { name: 'Save settings' }));
		const term = screen.getByLabelText('Term 1');
		await waitFor(() => expect(term).toHaveAttribute('aria-invalid', 'true'));
		expect(term).toHaveAccessibleDescription("duplicate term 'Fox'");
	});

	it('saves the pipeline and the glossary', async () => {
		const { onsaved } = await setup();
		await fireEvent.input(screen.getByLabelText('Translate into'), { target: { value: 'de' } });
		expect(screen.getByText('You have unsaved changes.')).toBeInTheDocument();
		await fireEvent.click(screen.getByRole('button', { name: 'Save settings' }));
		await waitFor(() => expect(onsaved).toHaveBeenCalled());
		expect(mocks.savePipeline.mock.calls[0][1].target_language).toBe('de');
		expect(mocks.saveGlossary.mock.calls[0][1]).toEqual(savedGlossary);
		expect(screen.getByText('All changes saved.')).toBeInTheDocument();
	});

	it('applies a preset (keeping the languages) and resets to the saved settings', async () => {
		await setup();
		expect(screen.getByText('Custom settings.', { exact: false })).toBeInTheDocument();
		await fireEvent.click(screen.getByRole('button', { name: 'Apply preset' }));
		expect(screen.getByLabelText('Effort')).toHaveValue('low');
		expect(screen.getByLabelText('Chunk size (tokens)')).toHaveValue(2000);
		expect(screen.getByLabelText('Style instructions')).toHaveValue('');
		expect(screen.getByLabelText('Translate into')).toHaveValue('pt-BR');
		expect(screen.getByText(/match the “fast” preset/)).toBeInTheDocument();
		expect(screen.getByText('You have unsaved changes.')).toBeInTheDocument();

		await fireEvent.click(screen.getByRole('button', { name: 'Discard changes' }));
		expect(screen.getByLabelText('Effort')).toHaveValue('medium');
		expect(screen.getByLabelText('Chunk size (tokens)')).toHaveValue(1500);
		expect(screen.getByText('All changes saved.')).toBeInTheDocument();
	});

	it('disables effort for engines that ignore it', async () => {
		await setup();
		await fireEvent.click(screen.getByRole('radio', { name: /Fake \(testing\)/ }));
		expect(screen.getByLabelText('Effort')).toBeDisabled();
	});

	it('adapts the engine label, check note and model suggestions to the engine', async () => {
		const capabilities = {
			structured_output: true,
			reports_usage: true,
			supports_effort: false,
			subscription_based: false
		};
		app.engines = [
			...app.engines,
			{
				id: 'gemini-cli',
				display_name: 'Gemini CLI',
				subscription_based: false,
				setup_hint: 'x',
				capabilities
			},
			{
				id: 'ollama',
				display_name: 'Ollama (local models)',
				subscription_based: false,
				setup_hint: 'y',
				capabilities
			}
		];
		const { container } = await setup();
		const suggestions = () =>
			[...container.querySelectorAll('#model-options option')].map((o) => o.getAttribute('value'));

		expect(suggestions()).toContain('claude-opus-5-5');
		expect(screen.getByText('Sends one tiny request with your plan.')).toBeInTheDocument();
		expect(screen.getByRole('radio', { name: /Ollama \(local models\)/ })).toHaveAccessibleName(
			/Runs on your computer/
		);

		await fireEvent.click(screen.getByRole('radio', { name: /Gemini CLI/ }));
		expect(suggestions()).toEqual(['auto', 'pro', 'flash', 'flash-lite']);
		expect(screen.getByText('Sends one tiny request.')).toBeInTheDocument();

		await fireEvent.click(screen.getByRole('radio', { name: /Ollama/ }));
		expect(suggestions()).toEqual([]);
		expect(screen.queryByText(/Sends one tiny request/)).not.toBeInTheDocument();
	});

	it('imports a glossary CSV and exports one that round-trips', async () => {
		await setup();
		const csv = 'term,translation,note\nHare,Lebre,animal\nFox,Raposa velha,\n';
		const input = screen.getByLabelText('Glossary CSV file') as HTMLInputElement;
		const file = new File([csv], 'glossary.csv', { type: 'text/csv' });
		Object.defineProperty(input, 'files', { value: [file], configurable: true });
		await fireEvent.change(input);
		await waitFor(() => expect(screen.getByLabelText('Term 2')).toHaveValue('Hare'));
		expect(screen.getByLabelText('Translation 1')).toHaveValue('Raposa velha');
		expect(toasts.items.at(-1)?.message).toBe('Imported 2 terms (1 new, 1 replaced).');

		let exported: Blob | null = null;
		const createObjectURL = vi.fn((blob: Blob) => {
			exported = blob;
			return 'blob:x';
		});
		vi.stubGlobal('URL', Object.assign(URL, { createObjectURL, revokeObjectURL: vi.fn() }));
		const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => undefined);
		await fireEvent.click(screen.getByRole('button', { name: 'Export CSV' }));
		expect(click).toHaveBeenCalled();
		expect(csvToGlossary(await exported!.text())).toEqual([
			{ term: 'Fox', translation: 'Raposa velha', note: '' },
			{ term: 'Hare', translation: 'Lebre', note: 'animal' }
		]);
		vi.unstubAllGlobals();
	});

	it('reports a bad CSV without changing the glossary', async () => {
		await setup();
		const input = screen.getByLabelText('Glossary CSV file') as HTMLInputElement;
		Object.defineProperty(input, 'files', {
			value: [new File(['"unterminated'], 'bad.csv')],
			configurable: true
		});
		await fireEvent.change(input);
		await waitFor(() => expect(toasts.items.at(-1)?.message).toMatch(/Could not import “bad.csv”/));
		expect(screen.getAllByLabelText(/^Term \d/)).toHaveLength(1);
	});

	it('adds and removes glossary rows', async () => {
		await setup();
		await fireEvent.click(screen.getByRole('button', { name: 'Add term' }));
		expect(screen.getAllByLabelText(/^Term \d/)).toHaveLength(2);
		await fireEvent.click(screen.getByRole('button', { name: 'Remove term 1' }));
		expect(screen.getAllByLabelText(/^Term \d/)).toHaveLength(1);
		expect(screen.getByLabelText('Term 1')).toHaveValue('');
	});
});
