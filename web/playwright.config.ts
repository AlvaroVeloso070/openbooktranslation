import { defineConfig } from '@playwright/test';

// End-to-end specs live in web/e2e/ and run against `obt serve --engine fake` (epic E06).
// Until then there are no specs, and `pnpm test:e2e` passes with no tests.
export default defineConfig({
	testDir: 'e2e',
	testMatch: '**/*.spec.ts',
	forbidOnly: !!process.env.CI,
	reporter: process.env.CI ? 'github' : 'list'
});
