import { expect, test } from '@playwright/test'

test('Phase 11.10 task filtering and advanced debug access are kept separate', async ({ page }) => {
  let posts=0
  page.on('request', request => {if(request.method()==='POST')posts++})
  await page.goto('/recognition')
  const table=page.locator('.task-card').filter({hasText:'任务列表'})
  await expect(table.locator('tr').filter({hasText:'画像排序'})).toBeVisible()
  await page.getByPlaceholder('搜索测试集或任务 ID').fill('not-a-real-dataset')
  await expect(table.getByText('暂无识别任务')).toBeVisible()
  await page.getByPlaceholder('搜索测试集或任务 ID').fill('')
  await expect(table.locator('tr').filter({hasText:'画像排序'})).toBeVisible()
  await page.goto('/settings')
  await page.getByRole('tab',{name:'高级工具'}).click()
  await page.getByRole('link',{name:'进入'}).click()
  await expect(page).toHaveURL(/\/recognition\/debug$/)
  await expect(page.getByRole('heading',{name:'识别任务调试'})).toBeVisible()
  await expect(page.getByText('旧版模拟任务与本地扫描')).toBeVisible()
  await expect(page.getByRole('heading',{name:'新建识别任务'})).toHaveCount(0)
  expect(posts).toBe(0)
})
