import { test, expect } from '@playwright/test'
import { resolve } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'

test('standalone overview groups by bill type and filters fields without changing totals', async ({ page }) => {
  const fixture = resolve(fileURLToPath(new URL('.', import.meta.url)),
    '../../../workspace/recovery/overview-report-fixture.html')
  await page.goto(pathToFileURL(fixture).href)
  await expect(page.locator('.overview-type-section')).toHaveCount(2)
  await expect(page.locator('#overview-visible')).toContainText('4 / 4')
  const total = await page.locator('.stats').innerText()
  await page.locator('#overview-type').selectOption('HE02-001')
  await expect(page.locator('.overview-type-section:visible')).toHaveCount(1)
  await expect(page.locator('.overview-type-section:visible')).toContainText('給付金')
  await expect(page.locator('#overview-visible')).toContainText('1 / 4')
  await page.locator('#overview-type').selectOption('')
  await page.locator('#overview-search').fill('患者氏名')
  await expect(page.locator('tr[data-search]:visible')).toHaveCount(1)
  await expect(page.locator('tr[data-search]:visible')).toContainText('患者氏名')
  await page.locator('#overview-search').fill('診療 点数')
  await expect(page.locator('tr[data-search]:visible')).toHaveCount(1)
  await expect(page.locator('tr[data-search]:visible')).toContainText('点数')
  await page.locator('#overview-search').fill('nonexistentZZ')
  await expect(page.locator('#overview-no-results')).toBeVisible()
  await page.locator('#overview-reset').click()
  await expect(page.locator('.overview-type-section:visible')).toHaveCount(2)
  await expect(page.locator('#overview-visible')).toContainText('4 / 4')
  expect(await page.locator('.stats').innerText()).toBe(total)
  await expect(page.locator('script')).toHaveCount(1)
})
