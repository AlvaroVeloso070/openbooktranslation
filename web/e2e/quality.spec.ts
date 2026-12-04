import { readFileSync } from 'node:fs';
import { expect, importBook, runToCompletion, test } from './helpers';

// The main server's fake engine answers the analysis with two names and the LLM review with
// every block's translation plus " (revisto)" (playwright.config.ts).
test('analyze, translate with the quality preset, see findings and corrections, export bilingual', async ({
	page
}) => {
	const slug = await importBook(page, 'pt-BR');

	// Configure: the quality preset turns the analysis and the review on.
	await page.getByLabel('Preset', { exact: true }).selectOption('quality');
	await page.getByRole('button', { name: 'Apply preset' }).click();
	await expect(page.getByRole('checkbox', { name: /Analyze the book first/ })).toBeChecked();
	await expect(page.getByRole('checkbox', { name: /Check the translation/ })).toBeChecked();
	await expect(page.getByRole('checkbox', { name: /Let the engine correct/ })).toBeChecked();
	await page.getByLabel('Blocks to send').selectOption('all');
	await page.getByRole('button', { name: 'Save settings' }).click();
	await expect(page.getByText('All changes saved.')).toBeVisible();

	// Run the analysis now: new glossary entries and style notes.
	await page.getByRole('button', { name: 'Run analysis now' }).click();
	await expect(page.getByText('Analysis done: 2 new glossary entries (2 proposed).')).toBeVisible();
	await expect(page.getByLabel('Term 1')).toHaveValue('Fox');
	await expect(page.getByLabel('Translation 1')).toHaveValue('Raposa');
	await expect(page.getByText('From the analysis · name')).toHaveCount(2);
	await expect(page.getByRole('textbox', { name: 'Style notes' })).toHaveValue(
		'Plain, lively fable prose for young readers.'
	);
	await expect(page.getByText(/Last analyzed/)).toBeVisible();

	// Translate: the review runs after the translation and corrects every block.
	await runToCompletion(page, slug);
	await expect(
		page.getByText(/^Checks: \d+ findings? in \d+ blocks?; the engine corrected \d+ blocks?\.$/)
	).toBeVisible();

	// Review: the blocks the review corrected, with the change.
	await page.goto(`/projects/${slug}/review`);
	await page.getByRole('button', { name: /The Fox and the Grapes/ }).click();
	await page.getByLabel('Quality', { exact: true }).selectOption('revised');
	const row = page.locator('tr[data-block]').nth(1);
	await expect(row.locator('td.target')).toContainText('(revisto)');
	await row.getByText('Corrected by the review').click();
	await expect(row.getByLabel('Changes made by the review').locator('ins')).toContainText('(revisto)');

	// The fake translations keep the English "Fox": the glossary check flags them (and the
	// findings show on the blocks).
	await page.getByLabel('Quality', { exact: true }).selectOption('glossary');
	const flagged = page.locator('tr[data-block]').first();
	await expect(flagged.getByText(/^QA \d+$/)).toBeVisible();
	await expect(flagged.getByRole('list', { name: 'Quality findings' })).toContainText(
		"glossary: 'Fox' should be translated as 'Raposa'"
	);

	// Export: the bilingual EPUB keeps the original and adds the translation.
	await page.goto(`/projects/${slug}/export`);
	await page.getByLabel('Format').selectOption('bilingual-epub');
	await expect(page.getByText(/Each paragraph of the original is followed by its translation/)).toBeVisible();
	await page.getByRole('button', { name: 'Build export' }).click();
	await expect(page.getByRole('heading', { name: /\.bilingual\.epub$/ })).toBeVisible();
	const downloadPromise = page.waitForEvent('download');
	await page.getByRole('link', { name: 'Download', exact: true }).click();
	const download = await downloadPromise;
	expect(download.suggestedFilename()).toMatch(/\.pt-BR\.bilingual\.epub$/);
	const bytes = readFileSync(await download.path());
	expect(bytes.subarray(0, 2).toString()).toBe('PK');
});
