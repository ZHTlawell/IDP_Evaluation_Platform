import { test, expect } from '@playwright/test'
import { resolve } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'

test('AC-24: standalone offline HTML searches, filters and sorts error rows', async ({ page }) => {
  const fixture = resolve(fileURLToPath(new URL('.', import.meta.url)), '../../../workspace/recovery/phase5_1_browser_fixture.html')
  await page.goto(pathToFileURL(fixture).href)
  const rows = page.locator('tr[data-report-filter]')
  await expect(rows).toHaveCount(2)
  await expect(page.locator('#report-visible-count')).toHaveText('匹配 2 / 2 条明细')
  await page.locator('#report-result-filter').selectOption('W')
  await expect(page.locator('tr[data-report-filter]:visible')).toHaveCount(1)
  await expect(page.locator('tr[data-report-filter]:visible')).toContainText('claim_Z')
  await page.locator('#report-result-filter').selectOption('')
  await page.locator('#report-search').fill('claim_A')
  await expect(page.locator('tr[data-report-filter]:visible')).toHaveCount(1)
  await expect(page.locator('tr[data-report-filter]:visible')).toContainText('claim_A')
  await page.locator('#report-search').fill('')
  await page.locator('#report-sort').selectOption('asc')
  await expect(rows.first()).toContainText('claim_A')
  await page.locator('#report-sort').selectOption('original')
  await expect(rows.first()).toContainText('claim_Z')
})
