import { test, expect } from '@playwright/test'

test('recognition page indexes local synthetic receipts only', async ({ page }) => {
  await page.goto('/recognition')
  await expect(page.getByRole('heading', { name: '识别任务' })).toBeVisible()
  await expect(page.getByText('真实 IDP 未启用')).toBeVisible()
  await page.getByRole('button', { name: '生成合成演示数据包' }).click()
  await expect(page.getByText('sample_invoice.png')).toBeVisible()
  await expect(page.getByText('sample_receipt.png')).toBeVisible()
  await expect(page.getByText('staging/source_files/demo')).toBeVisible()
  await expect(page.getByText('PREPROCESSED 已验证：否')).toBeVisible()
})
