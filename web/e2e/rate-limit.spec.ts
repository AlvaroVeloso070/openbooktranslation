import { expect, importBook, test } from './helpers';

// Runs against the server whose fake engine is scripted (playwright.config.ts): engine calls 3
// and 10 of the process answer with a rate limit. The two tests run in this order.
test.describe.configure({ mode: 'serial' });

test('a rate limit shows the banner; resuming completes the run', async ({ page }) => {
	const slug = await importBook(page, 'pt-BR');
	await page.goto(`/projects/${slug}/run`);
	await page.getByRole('button', { name: /Start/ }).click();

	const banner = page.getByRole('alert').filter({ hasText: "the engine's usage limit was reached" });
	await expect(banner).toBeVisible();
	await expect(banner).toContainText(/in \d+:\d\d/);
	await expect(page.getByText('Paused', { exact: true })).toBeVisible();
	await expect(page.getByRole('button', { name: 'Pause' })).toBeDisabled();

	await banner.getByRole('button', { name: 'Resume now' }).click();
	await expect(banner).toBeHidden();
	await expect(page.getByRole('progressbar').first()).toHaveAttribute('aria-valuenow', '100');
	await expect(page.getByRole('heading', { name: 'Every block is translated' })).toBeVisible();
});

test('auto-resume resumes by itself when the countdown ends', async ({ page }) => {
	const slug = await importBook(page, 'pt-BR');
	await page.goto(`/projects/${slug}/run`);
	await page.getByRole('button', { name: /Start/ }).click();

	const banner = page.getByRole('alert').filter({ hasText: "the engine's usage limit was reached" });
	await expect(banner).toBeVisible();
	await banner.getByLabel('Resume automatically').check();
	await expect(banner).toBeHidden({ timeout: 20_000 });
	await expect(page.getByRole('heading', { name: 'Every block is translated' })).toBeVisible();
});
