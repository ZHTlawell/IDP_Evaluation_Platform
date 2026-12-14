import { expect, test } from '@playwright/test'

test('Phase 11.10 task drawer shows real local diagnostics without API writes', async ({ page }) => {
  let posts = 0
  page.on('request', request => { if (request.method() === 'POST') posts++ })
  await page.goto('/recognition')
  await expect(page.getByRole('heading', { name: '任务列表' })).toBeVisible()
  const row = page.locator('.task-card').filter({ hasText: '任务列表' }).locator('tr')
    .filter({ hasText: '画像排序' }).first()
  await expect(row.getByRole('button', { name: '详情' })).toBeVisible()
  await row.getByRole('button', { name: '详情' }).click()
  await expect(page.getByRole('dialog', { name: '任务详情' })).toBeVisible()
  await expect(page.getByText('13 / 13')).toBeVisible()
  await expect(page.getByRole('tab', { name: /异常记录/ })).toBeVisible()
  await page.getByRole('tab', { name: /异常记录/ }).click()
  const panel=page.getByRole('tabpanel', { name: /异常记录/ })
  await expect(panel.getByText('案件异常').first()).toBeVisible()
  await expect(panel.getByText('导出待核对').first()).toBeVisible()
  await page.getByRole('tab', { name: '执行日志' }).click()
  await expect(page.getByRole('columnheader', { name: '执行结果' })).toBeVisible()
  expect(posts).toBe(0)
})
