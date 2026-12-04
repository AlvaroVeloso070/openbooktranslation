/**
 * Book import (`POST /api/projects`, multipart). Uses XMLHttpRequest because `fetch` cannot
 * report upload progress.
 */
import { networkError, toApiError } from './client';
import type { ProjectOut } from './types';

export interface ImportFields {
	target_language: string;
	preset?: string;
	source_language?: string | null;
	title?: string | null;
}

export function importBook(
	file: File,
	fields: ImportFields,
	onProgress?: (fraction: number) => void
): Promise<ProjectOut> {
	const form = new FormData();
	form.append('file', file, file.name);
	form.append('target_language', fields.target_language);
	if (fields.preset) form.append('preset', fields.preset);
	if (fields.source_language) form.append('source_language', fields.source_language);
	if (fields.title) form.append('title', fields.title);

	return new Promise((resolve, reject) => {
		const xhr = new XMLHttpRequest();
		xhr.open('POST', '/api/projects');
		xhr.responseType = 'text';
		xhr.upload.addEventListener('progress', (event) => {
			if (event.lengthComputable && event.total > 0) onProgress?.(event.loaded / event.total);
		});
		xhr.addEventListener('load', () => {
			let body: unknown;
			try {
				body = JSON.parse(xhr.responseText);
			} catch {
				body = null;
			}
			if (xhr.status >= 200 && xhr.status < 300) {
				onProgress?.(1);
				resolve(body as ProjectOut);
			} else reject(toApiError(xhr.status, body));
		});
		xhr.addEventListener('error', () => reject(networkError()));
		xhr.addEventListener('abort', () => reject(networkError()));
		xhr.send(form);
	});
}
