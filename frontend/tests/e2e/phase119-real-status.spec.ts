import { expect, test } from '@playwright/test'

test('Phase 11.9 diagnostics remain available in the Phase 11.10 drawer',async ({page})=>{
  let posts=0
  page.on('request',req=>{if(req.method()==='POST')posts++})
  await page.goto('/recognition')
  const row=page.locator('.task-card').filter({hasText:'任务列表'}).locator('tr').filter({hasText:'画像排序'}).first()
  await row.getByRole('button',{name:'详情'}).click()
  const dialog=page.getByRole('dialog',{name:'任务详情'})
  await expect(dialog).toBeVisible()
  await expect(dialog.getByText('13 / 13')).toBeVisible()
  await dialog.getByRole('tab',{name:/异常记录/}).click()
  const issues=dialog.getByRole('tabpanel',{name:/异常记录/})
  await expect(issues.getByText('案件异常').first()).toBeVisible()
  await expect(issues.getByText('空 ZIP').first()).toBeVisible()
  await expect(issues.getByText('导出待核对').first()).toBeVisible()
  expect(posts).toBe(0)
})
