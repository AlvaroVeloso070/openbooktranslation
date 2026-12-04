import { fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '#lib/api/client.ts';
import { toasts } from '#lib/stores/toasts.svelte.ts';
import { project } from '#lib/testing/fixtures.ts';
import DropZone from './DropZone.svelte';

function setup(targetLanguage = 'pt-BR') {
	const upload = vi.fn();
	const onimported = vi.fn();
	render(DropZone, { props: { targetLanguage, presets: ['fast', 'quality'], onimported, upload } });
	const pick = (file: File) => {
		const input = screen.getByLabelText('Book file', { exact: true }) as HTMLInputElement;
		Object.defineProperty(input, 'files', { value: [file], configurable: true });
		return fireEvent.change(input);
	};
	return { upload, onimported, pick };
}

const book = () => new File(['x'], 'fables.epub', { type: 'application/epub+zip' });

beforeEach(() => toasts.clear());

describe('DropZone', () => {
	it('uploads the picked file with the target language and preset', async () => {
		const { upload, onimported, pick } = setup();
		let progress: (fraction: number) => void = () => undefined;
		let finish: (value: unknown) => void = () => undefined;
		upload.mockImplementation((_file, _fields, onProgress) => {
			progress = onProgress;
			return new Promise((resolve) => (finish = resolve));
		});
		await fireEvent.change(screen.getByLabelText('Preset'), { target: { value: 'quality' } });
		await pick(book());
		expect(upload).toHaveBeenCalledWith(
			expect.any(File),
			{ target_language: 'pt-BR', preset: 'quality' },
			expect.any(Function)
		);

		progress(0.5);
		await waitFor(() =>
			expect(screen.getByRole('progressbar', { name: 'Uploading fables.epub' })).toHaveAttribute(
				'aria-valuenow',
				'50'
			)
		);
		progress(1);
		await waitFor(() => expect(screen.getByText('Reading the book…')).toBeInTheDocument());

		finish(project());
		await waitFor(() =>
			expect(onimported).toHaveBeenCalledWith(expect.objectContaining({ slug: 'three-fables' }))
		);
		expect(toasts.items.at(-1)?.message).toBe('Imported “Three Fables”.');
		expect(screen.getByRole('button', { name: 'Choose a file' })).toBeInTheDocument();
	});

	it('accepts a dropped file', async () => {
		const { upload } = setup();
		upload.mockResolvedValue(project());
		const zone = screen.getByRole('group', { name: 'Drop zone for a book' });
		await fireEvent.dragEnter(zone);
		expect(zone).toHaveClass('over');
		await fireEvent.drop(zone, { dataTransfer: { files: [book()] } });
		expect(zone).not.toHaveClass('over');
		expect(upload).toHaveBeenCalledTimes(1);
	});

	it('refuses files it cannot read without uploading', async () => {
		const { upload, pick } = setup();
		await pick(new File(['x'], 'notes.odt'));
		expect(upload).not.toHaveBeenCalled();
		expect(toasts.items.at(-1)).toMatchObject({
			message: '“notes.odt” is not a book this tool can read.',
			kind: 'error'
		});
	});

	it('accepts Word and PDF books, and says a PDF is being converted', async () => {
		const { upload, pick } = setup();
		const input = screen.getByLabelText('Book file', { exact: true });
		expect(input.getAttribute('accept')).toContain('.docx');
		expect(input.getAttribute('accept')).toContain('.pdf');
		upload.mockResolvedValueOnce(project());
		await pick(new File(['x'], 'Manuscript.DOCX'));
		await waitFor(() => expect(upload).toHaveBeenCalledTimes(1));

		upload.mockImplementationOnce((_file, _fields, onProgress) => {
			onProgress(1);
			return new Promise(() => undefined);
		});
		await pick(new File(['x'], 'scan.pdf'));
		await waitFor(() =>
			expect(
				screen.getByText('Converting the PDF to EPUB (this can take a few minutes)…')
			).toBeInTheDocument()
		);
		expect(upload).toHaveBeenCalledTimes(2);
	});

	it('asks for a valid target language first', async () => {
		const { upload, pick } = setup('not a tag!');
		expect(screen.getByLabelText('Translate into')).toHaveAccessibleDescription(/Use a language tag/);
		await pick(book());
		expect(upload).not.toHaveBeenCalled();
		expect(toasts.items.at(-1)?.message).toBe('Choose the language to translate into first.');
	});

	it('shows the server error and lets the user try again', async () => {
		const { upload, onimported, pick } = setup();
		upload.mockRejectedValue(
			new ApiError(400, { code: 'unsupported_format', message: 'The EPUB has no spine.' })
		);
		await pick(book());
		await waitFor(() => expect(toasts.items.at(-1)?.message).toBe('The EPUB has no spine.'));
		expect(onimported).not.toHaveBeenCalled();
		expect(screen.getByRole('button', { name: 'Choose a file' })).toBeInTheDocument();
	});
});
