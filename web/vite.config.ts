import { defineConfig } from 'vitest/config';
import adapter from '@sveltejs/adapter-static';
import { sveltekit } from '@sveltejs/kit/vite';
import { svelteTesting } from '@testing-library/svelte/vite';

// The built UI ships inside the Python package and is served by FastAPI (ADR 0004).
const STATIC_OUT = '../src/openbooktranslation/server/static';

// `pnpm dev` forwards /api to a running `obt serve --port 8765` (OBT_API to change). The server
// only accepts writes from its own origin, so the proxy presents that origin.
const API = process.env.OBT_API ?? 'http://127.0.0.1:8765';

export default defineConfig({
	plugins: [
		sveltekit({
			compilerOptions: {
				// Force runes mode for the project, except for libraries. Can be removed in svelte 6.
				runes: ({ filename }) => (filename.split(/[/\\]/).includes('node_modules') ? undefined : true)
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
	server: {
		proxy: {
			'/api': {
				target: API,
				changeOrigin: true,
				configure: (proxy) => proxy.on('proxyReq', (request) => request.setHeader('origin', API))
			}
		}
	},
	test: {
		environment: 'jsdom',
		include: ['src/**/*.{test,spec}.{js,ts}'],
		setupFiles: ['./vitest-setup.ts'],
		expect: { requireAssertions: true }
	}
});
