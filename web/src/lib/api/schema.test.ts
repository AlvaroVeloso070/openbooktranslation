// @vitest-environment node
import { readFile } from 'node:fs/promises';
import { describe, expect, it } from 'vitest';
import { generate, SCHEMA } from '../../../scripts/gen-api.js';

describe('generated API types', () => {
	it('match the OpenAPI export (run `pnpm gen:api` after changing the API)', async () => {
		const current = await readFile(SCHEMA, 'utf-8');
		expect(current === (await generate()), 'src/lib/api/schema.d.ts is stale: run `pnpm gen:api`').toBe(true);
	}, 20_000);
});
