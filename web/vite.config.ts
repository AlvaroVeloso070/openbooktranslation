import { defineConfig } from 'vitest/config';
import adapter from '@sveltejs/adapter-static';
import { sveltekit } from '@sveltejs/kit/vite';
import { svelteTesting } from '@testing-library/svelte/vite';

// The built UI ships inside the Python package and is served by FastAPI (ADR 0004).
const STATIC_OUT = '../src/openbooktranslation/server/static';

export default defineConfig({
	plugins: [
		sveltekit({
			compilerOptions: {
				// Force runes mode for the project, except for libraries. Can be removed in svelte 6.
				runes: ({ filename }) =>
					filename.split(/[/\\]/).includes('node_modules') ? undefined : true
			},
			// SPA mode: every unknown path falls back to index.html; FastAPI mirrors this.
			adapter: adapter({
				pages: STATIC_OUT,
				assets: STATIC_OUT,
				fallback: 'index.html',
				strict: true
			})
		}),
		svelteTesting()
	],
	test: {
		environment: 'jsdom',
		include: ['src/**/*.{test,spec}.{js,ts}'],
		setupFiles: ['./vitest-setup.ts'],
		expect: { requireAssertions: true }
	}
});
