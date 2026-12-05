import { fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { ExportOut } from '#lib/api/types.ts';
import { toasts } from '#lib/stores/toasts.svelte.ts';
import { project } from '#lib/testing/fixtures.ts';
import ExportScreen from './ExportScreen.svelte';

const mocks = vi.hoisted(() => ({
	exports: vi.fn(),
	buildExport: vi.fn(),
	uploadCover: vi.fn(),
	deleteCover: vi.fn()
}));

vi.mock('#lib/api/client.ts', async (original) => ({
	...(await original<typeof import('#lib/api/client.ts')>()),
	api: mocks
}));

function report(overrides: Partial<ExportOut> = {}): ExportOut {
	return {
		name: 'garden.pt-BR.epub',
		size: 2048,
		modified_at: '2026-12-04T10:00:00Z',
		url: '/api/projects/garden/exports/garden.pt-BR.epub',
		format: 'epub',
		total: 10,
		translated: 10,
		edited: 0,
		untranslated: 0,
		failed: 0,
		invalid: [],
		pages: 312,
		cover: 'found',
		warnings: [],
		...overrides
	};
}

const cover = (version: string) => ({
	url: `/api/projects/garden/cover?v=${version}`,
	media_type: 'image/jpeg',
	width: 1600,
	height: 2560
});

beforeEach(() => {
	toasts.clear();
	for (const mock of Object.values(mocks)) mock.mockReset();
	mocks.exports.mockResolvedValue([]);
});

function chooseFile(file: File) {
	const input = document.getElementById('export-cover-file') as HTMLInputElement;
	Object.defineProperty(input, 'files', { value: [file], configurable: true });
	return fireEvent.change(input);
}

describe('ExportScreen', () => {
	it("says EPUB exports use the book's own cover when none was chosen", async () => {
		render(ExportScreen, { props: { project: project({ slug: 'garden' }) } });
		expect(screen.getByRole('heading', { name: 'Cover' })).toBeInTheDocument();
		expect(screen.getByText(/use the book's own cover/)).toBeInTheDocument();
		expect(screen.queryByRole('img')).not.toBeInTheDocument();
		expect(screen.queryByRole('button', { name: 'Remove cover' })).not.toBeInTheDocument();
		await waitFor(() => expect(mocks.exports).toHaveBeenCalled());
	});

	it('uploads a chosen cover and shows it', async () => {
		mocks.uploadCover.mockResolvedValue(cover('1'));
		render(ExportScreen, { props: { project: project({ slug: 'garden' }) } });
		const file = new File([new Uint8Array([1, 2, 3])], 'cover.png', { type: 'image/png' });
		await chooseFile(file);

		await waitFor(() => expect(screen.getByRole('img', { name: 'The chosen cover' })).toBeInTheDocument());
		expect(mocks.uploadCover).toHaveBeenCalledWith('garden', file);
		expect(screen.getByRole('img')).toHaveAttribute('src', '/api/projects/garden/cover?v=1');
		expect(screen.getByRole('button', { name: 'Change cover' })).toBeInTheDocument();
		expect(toasts.items[0].message).toMatch(/Cover saved/);
	});

	it('keeps the screen as it was when the upload fails', async () => {
		mocks.uploadCover.mockRejectedValue(new Error('unsupported'));
		render(ExportScreen, { props: { project: project({ slug: 'garden' }) } });
		await chooseFile(new File(['x'], 'notes.txt', { type: 'text/plain' }));

		await waitFor(() => expect(mocks.uploadCover).toHaveBeenCalled());
		expect(screen.queryByRole('img')).not.toBeInTheDocument();
		expect(screen.getByRole('button', { name: 'Choose cover' })).toBeEnabled();
	});

	it('removes the chosen cover', async () => {
		mocks.deleteCover.mockResolvedValue(undefined);
		render(ExportScreen, {
			props: { project: project({ slug: 'garden', cover_url: '/api/projects/garden/cover?v=7' }) }
		});
		expect(screen.getByRole('img', { name: 'The chosen cover' })).toBeInTheDocument();
		await fireEvent.click(screen.getByRole('button', { name: 'Remove cover' }));

		await waitFor(() => expect(screen.queryByRole('img')).not.toBeInTheDocument());
		expect(mocks.deleteCover).toHaveBeenCalledWith('garden');
		expect(screen.getByRole('button', { name: 'Choose cover' })).toBeInTheDocument();
	});

	it('keeps the cover when removing it fails', async () => {
		mocks.deleteCover.mockRejectedValue(new Error('offline'));
		render(ExportScreen, {
			props: { project: project({ slug: 'garden', cover_url: '/api/projects/garden/cover?v=7' }) }
		});
		await fireEvent.click(screen.getByRole('button', { name: 'Remove cover' }));

		await waitFor(() => expect(mocks.deleteCover).toHaveBeenCalled());
		expect(screen.getByRole('img', { name: 'The chosen cover' })).toBeInTheDocument();
	});

	it('has no cover block for books that cannot be written as EPUB', () => {
		render(ExportScreen, {
			props: { project: project({ slug: 'garden', source_format: 'md', output_formats: ['md'] }) }
		});
		expect(screen.queryByRole('heading', { name: 'Cover' })).not.toBeInTheDocument();
	});

	it('reports the e-reader optimization of an EPUB export', async () => {
		mocks.buildExport.mockResolvedValue(
			report({ pages: 1234, cover: 'custom', warnings: ['The cover is an SVG image.'] })
		);
		render(ExportScreen, { props: { project: project({ slug: 'garden' }) } });
		await fireEvent.click(screen.getByRole('button', { name: 'Build export' }));

		expect(
			await screen.findByText(/Ready for Kindle and Kobo: 1,234 pages, cover: your image\./)
		).toBeInTheDocument();
		expect(screen.getByText('The cover is an SVG image.')).toBeInTheDocument();
		expect(mocks.buildExport).toHaveBeenCalledWith('garden', 'epub');
	});

	it('reports an export without page numbers', async () => {
		mocks.buildExport.mockResolvedValue(report({ pages: null, cover: 'none' }));
		render(ExportScreen, { props: { project: project({ slug: 'garden' }) } });
		await fireEvent.click(screen.getByRole('button', { name: 'Build export' }));

		expect(await screen.findByText(/no page numbers, cover: none\./)).toBeInTheDocument();
	});

	it('says nothing about e-readers for exports that were not optimized', async () => {
		mocks.buildExport.mockResolvedValue(
			report({ name: 'garden.pt-BR.md', format: 'md', pages: null, cover: null })
		);
		render(ExportScreen, { props: { project: project({ slug: 'garden' }) } });
		await fireEvent.click(screen.getByRole('button', { name: 'Build export' }));

		await screen.findByRole('heading', { name: 'garden.pt-BR.md' });
		expect(screen.queryByText(/Ready for Kindle and Kobo/)).not.toBeInTheDocument();
	});
});
