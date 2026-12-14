import { test, expect } from '@playwright/test'
import { resolve } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'

test('AC-24 Phase 5.2: offline table comparison shows actual/answer and row relations', async ({ page }) => {
  const fixture = resolve(fileURLToPath(new URL('.', import.meta.url)),
    '../../../workspace/recovery/phase5_2_browser_fixture.html')
  await page.goto(pathToFileURL(fixture).href)
  const table = page.locator('#table-cell-comparison')
  const cells = table.locator('tbody tr[data-report-kind="table-cell"]')
  await expect(cells).toHaveCount(6)
  await expect(table).toContainText('识别值')
  await expect(table).toContainText('标准答案')
  await expect(table).toContainText('源行：1 / 答案行：1')
  await expect(table).toContainText('源行：— / 答案行：2')
  await expect(table).toContainText('源行：2 / 答案行：—')
  await expect(table).toContainText('ＢＢＢ')
  await expect(table).toContainText('BBB')
  await expect(table).toContainText('<script>panic()</script>')
  await expect(page.locator('script')).toHaveCount(1)
  await page.locator('#report-result-filter').selectOption('M')
  await expect(cells.locator('visible=true')).toHaveCount(1)
  await expect(table.locator('tbody tr[data-report-kind="table-cell"]:visible')).toContainText('N1')
  await page.locator('#report-result-filter').selectOption('E')
  await expect(table.locator('tbody tr[data-report-kind="table-cell"]:visible')).toContainText('O2')
  await page.locator('#report-result-filter').selectOption('table')
  await expect(table.locator('tbody tr[data-report-kind="table-cell"]:visible')).toHaveCount(0)
  await page.locator('#report-result-filter').selectOption('')
  await page.locator('#report-search').fill('金額')
  await expect(table.locator('tbody tr[data-report-kind="table-cell"]:visible')).toHaveCount(3)
})
