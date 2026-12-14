import { test, expect } from '@playwright/test'

test('foundation home page and navigation', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByRole('heading', { name: '工作台' })).toBeVisible()
  await page.getByRole('navigation').getByRole('link', { name: /精度评测/ }).click()
  await expect(page.getByRole('heading', { name: '精度评测' })).toBeVisible()
})
