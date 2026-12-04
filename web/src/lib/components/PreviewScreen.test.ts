import { fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { ExportFileOut } from '#lib/api/types.ts';
import { toasts } from '#lib/stores/toasts.svelte.ts';
import { project } from '#lib/testing/fixtures.ts';
import PreviewScreen from './PreviewScreen.svelte';

const mocks = vi.hoisted(() => ({
	exports: vi.fn(),
	buildExport: vi.fn()
}));

vi.mock('#lib/api/client.ts', async (original) => ({
	...(await original<typeof import('#lib/api/client.ts')>()),
	api: mocks
}));

function exportFile(name: string): ExportFileOut {
	return {
		name,
		size: 10,
		modified_at: '2026-12-04T10:00:00Z',
		url: `/api/projects/garden/exports/${name}`
	};
}

const docxProject = () =>
	project({
		slug: 'garden',
		source_format: 'docx',
		original_filename: 'Garden.docx',
		output_formats: ['docx', 'epub']
	});

let fetchMock: ReturnType<typeof vi.fn>;

beforeEach(() => {
	toasts.clear();
	mocks.exports.mockReset();
	mocks.buildExport.mockReset();
	// The book never arrives: the tests look at what is requested, not at the reader.
	fetchMock = vi.fn(() => new Promise<Response>(() => undefined));
	vi.stubGlobal('fetch', fetchMock);
});

afterEach(() => vi.unstubAllGlobals());

describe('PreviewScreen', () => {
	it('offers a Word original as a download instead of showing it', async () => {
		mocks.exports.mockResolvedValue([]);
		render(PreviewScreen, { props: { project: docxProject() } });

		expect(screen.getByText(/The original DOCX file cannot be shown in the browser/)).toBeInTheDocument();
		const link = screen.getByRole('link', { name: 'Download it' });
		expect(link).toHaveAttribute('href', '/api/projects/garden/source');
		expect(link).toHaveAttribute('download', 'Garden.docx');
		await waitFor(() => expect(mocks.exports).toHaveBeenCalled());
		expect(fetchMock).not.toHaveBeenCalled();
	});

	it('previews and builds EPUB exports of a Word book', async () => {
		mocks.exports.mockResolvedValueOnce([exportFile('garden.pt-BR.docx')]);
		mocks.exports.mockResolvedValueOnce([exportFile('garden.pt-BR.docx'), exportFile('garden.pt-BR.epub')]);
		mocks.buildExport.mockResolvedValue({ name: 'garden.pt-BR.epub' });
		render(PreviewScreen, { props: { project: docxProject() } });

		await fireEvent.click(screen.getByLabelText('Latest export'));
		const build = await screen.findByRole('button', { name: 'Build an export' });
		await fireEvent.click(build);

		await waitFor(() => expect(mocks.buildExport).toHaveBeenCalledWith('garden', 'epub'));
		await waitFor(() =>
			expect(fetchMock).toHaveBeenCalledWith('/api/projects/garden/exports/garden.pt-BR.epub')
		);
	});

	it('reads an EPUB original in the reader', async () => {
		mocks.exports.mockResolvedValue([]);
		render(PreviewScreen, { props: { project: project() } });

		await waitFor(() => expect(fetchMock).toHaveBeenCalledWith('/api/projects/three-fables/source'));
		expect(screen.queryByText(/cannot be shown in the browser/)).not.toBeInTheDocument();
	});
});
