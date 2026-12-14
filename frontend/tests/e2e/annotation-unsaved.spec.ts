import { test, expect } from '@playwright/test'

test('AC-15 cancel switch keeps unsaved content; discard switches; failed save cannot switch', async ({ page }) => {
  await page.goto('/annotation')
  await page.getByRole('button', { name: '生成合成演示数据' }).click()
  const classified = page.locator('.bill-item').filter({ hasText: 'claim_D1' }).first()
  const unclassified = page.locator('.bill-item').filter({ hasText: 'claim_D2' }).first()
  await classified.click()
  const field = page.locator('.field-row').filter({ hasText: '氏名' }).locator('textarea')
  await expect(field).toBeVisible()
  const before = await field.inputValue()
  await field.fill('AC15-未保存修改')
  await unclassified.click()
  await expect(page.getByRole('dialog', { name: '当前账票有未保存修改' })).toBeVisible()
  await page.getByRole('button', { name: '取消切换' }).click()
  await expect(page.getByRole('dialog', { name: '当前账票有未保存修改' })).toHaveCount(0)
  await expect(page.getByRole('heading', { name: 'claim_D1' })).toBeVisible()
  await expect(field).toHaveValue('AC15-未保存修改')

  await unclassified.click()
  await page.getByRole('button', { name: '放弃修改并切换' }).click()
  await expect(page.getByRole('heading', { name: 'claim_D2' })).toBeVisible()
  await classified.click()
  await expect(page.locator('.field-row').filter({ hasText: '氏名' }).locator('textarea')).toHaveValue(before)

  await field.fill('AC15-保存失败测试')
  await unclassified.click()
  await page.route('**/api/v1/bills/*/annotation', async route => {
    if (route.request().method() === 'PUT') {
      await route.fulfill({ status: 409, json: {
        error: { code: 'ANSWER_VERSION_CONFLICT', message: 'synthetic conflict for AC15' }
      } })
    } else {
      await route.continue()
    }
  })
  await page.getByRole('button', { name: '保存后切换' }).click()
  await expect(page.getByRole('dialog', { name: '当前账票有未保存修改' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'claim_D1' })).toBeVisible()
  await expect(field).toHaveValue('AC15-保存失败测试')
  await page.unrouteAll()
})
