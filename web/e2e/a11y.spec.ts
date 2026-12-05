import AxeBuilder from '@axe-core/playwright'
import type { Page } from '@playwright/test'
import { BOOK, THEME_NAME, expect, importBook, paragraph, test, translate, useTheme, type Theme } from './helpers'

/** Runs axe (WCAG 2 A/AA) on the page as it is and returns its serious and critical violations. */
async function scan(page: Page, name: string): Promise<string[]> {
  // Let entrance transitions settle: half-faded text would be measured at the wrong contrast.
  await page.waitForTimeout(400)
  const results = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']).analyze()
  return results.violations
    .filter((v) => v.impact === 'serious' || v.impact === 'critical')
    .map((v) => `${name}: ${v.id} (${v.impact}): ${v.nodes.map((n) => `${n.target.join(' ')} ${n.failureSummary ?? ''}`).join(' | ')}`)
}

for (const theme of ['dark', 'light'] as Theme[]) {
  test(`every screen passes axe (${THEME_NAME[theme]})`, async ({ page }) => {
    test.setTimeout(150_000)
    await page.emulateMedia({ reducedMotion: 'reduce' })
    await useTheme(page, theme)
    const found: string[] = []
    const check = async (name: string) => found.push(...(await scan(page, `${THEME_NAME[theme]} ${name}`)))

    // Library, empty or not, and the import sheet.
    await page.goto('/')
    await expect(page.getByRole('heading', { name: 'Library', level: 1 })).toBeVisible()
    await expect(page.locator('html')).toHaveClass(theme === 'dark' ? /\bdark\b/ : /^(?!.*\bdark\b)/)
    const chooser = page.waitForEvent('filechooser')
    await page.getByRole('button', { name: 'Add book' }).first().click()
    await (await chooser).setFiles(BOOK)
    await expect(page.getByRole('dialog', { name: 'Add a book' })).toBeVisible()
    await check('import sheet')
    await page.keyboard.press('Escape')

    // Translate, before and after the run, and the book settings sheet.
    const slug = await importBook(page, { preset: 'Careful' })
    await check('translate')
    await page.getByRole('button', { name: 'Book settings' }).click()
    await expect(page.getByRole('dialog', { name: 'Book settings' }).getByRole('switch', { name: 'Analyze the book first' })).toBeVisible()
    await check('book settings')
    await page.keyboard.press('Escape')
    await translate(page, slug)
    await check('translate (done)')

    await page.goto('/')
    await expect(page.getByRole('list', { name: 'Books' }).getByRole('listitem').first()).toBeVisible()
    await check('library')
    await page.getByRole('radiogroup', { name: 'View' }).getByRole('radio', { name: 'List' }).click()
    await check('library (list)')
    await page.getByRole('radiogroup', { name: 'View' }).getByRole('radio', { name: 'Covers' }).click()
    await page.keyboard.press('ControlOrMeta+k')
    await expect(page.getByRole('dialog', { name: 'Search' })).toBeVisible()
    await check('command palette')
    await page.keyboard.press('Escape')

    // Review: the list, a selected paragraph with its findings, the editor, the retranslate popover.
    await page.goto(`/books/${slug}/review`)
    const row = paragraph(page, 'I. The Fox and the Grapes', 3)
    await expect(row).toBeVisible()
    await check('review')
    await row.click()
    await expect(row.getByRole('button', { name: 'Show changes' })).toBeVisible()
    await row.getByRole('button', { name: 'Show changes' }).click()
    await check('review (selected, with changes)')
    await row.getByRole('button', { name: /^Retranslate/ }).click()
    await expect(page.getByRole('form', { name: 'Retranslate' })).toBeVisible()
    await check('review (retranslate)')
    await page.keyboard.press('Escape')
    await row.getByRole('button', { name: /^Edit/ }).click()
    await page.keyboard.press('ControlOrMeta+A')
    await page.keyboard.type('Sem formatação')
    await expect(row.getByRole('button', { name: 'Insert start of em' })).toBeVisible()
    await check('review (editing, missing formatting)')
    await page.keyboard.press('Escape')
    const glossary = paragraph(page, 'I. The Fox and the Grapes', 1)
    await glossary.click()
    await glossary.getByRole('button', { name: 'Mark as fine' }).click()
    await expect(glossary.getByText('Glossary marked as fine')).toBeVisible()
    await check('review (a finding marked as fine)')
    await page
      .getByRole('radiogroup', { name: 'Show' })
      .getByRole('radio', { name: /^Edited/ })
      .click()
    await expect(page.getByText('No edits yet')).toBeVisible()
    await check('review (empty filter)')

    // Export, with a report.
    await page.goto(`/books/${slug}/export`)
    await page
      .getByRole('radiogroup', { name: 'Reading on' })
      .getByRole('radio', { name: /^Kindle/ })
      .click()
    await page.getByRole('button', { name: 'Export for Kindle' }).click()
    await expect(page.getByRole('region', { name: 'Export report' })).toBeVisible()
    await expect(page.getByRole('list', { name: 'Earlier exports' })).toBeVisible()
    await check('export')

    // Preview: the translation, the contents, the text settings, side by side, the original.
    await page.getByRole('region', { name: 'Export report' }).getByRole('link', { name: 'Open in reader' }).click()
    await expect(page.getByTestId('reader-page')).toHaveText(/^Page \d+ of \d+$/)
    await check('preview')
    await page.getByRole('button', { name: 'Contents' }).click()
    await expect(page.getByRole('navigation', { name: 'Contents' })).toBeVisible()
    await check('preview (contents)')
    await page.keyboard.press('Escape')
    await page.getByRole('button', { name: 'Text and layout' }).click()
    await expect(page.getByRole('slider', { name: 'Text size' })).toBeVisible()
    await check('preview (text and layout)')
    await page.keyboard.press('Escape')
    await page.getByRole('radiogroup', { name: 'Version' }).getByRole('radio', { name: 'Side by side' }).click()
    await expect(page.getByRole('region', { name: 'Original and translation side by side' })).toBeVisible()
    await expect(page.getByTestId('reader-page')).toHaveText(/^Paragraph \d+ of \d+$/)
    await check('preview (side by side)')
    await page
      .getByRole('radiogroup', { name: 'Version' })
      .getByRole('radio', { name: /^Original/ })
      .click()
    await expect(page.getByRole('region', { name: 'Original book' })).toBeVisible()
    await check('preview (original)')

    // The settings window, every panel.
    await page.goto('/')
    await page.getByRole('button', { name: 'Settings' }).click()
    const settings = page.getByRole('dialog', { name: 'Settings' })
    const sections = settings.getByRole('navigation', { name: 'Settings sections' })
    for (const section of ['Appearance', 'Engines', 'Translation', 'Quality checks', 'E-readers', 'Advanced', 'About']) {
      await sections.getByRole('button', { name: section }).click()
      await expect(settings.getByRole('heading', { name: section, level: 2 })).toBeVisible()
      if (section === 'Engines') {
        await settings.getByRole('button', { name: /^Anthropic API/ }).click()
        await expect(settings.getByTestId('api-key-source')).toBeVisible()
      }
      await page.waitForLoadState('networkidle')
      await check(`settings: ${section}`)
    }

    expect(found, 'serious or critical accessibility violations').toEqual([])
  })
}
