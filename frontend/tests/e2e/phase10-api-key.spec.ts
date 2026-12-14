import { test, expect } from '@playwright/test'

test('API environment accepts direct API Key and never exposes it in listing', async ({ page, request }) => {
  await page.goto('/settings')
  await page.getByRole('tab', { name: 'API 环境' }).click()
  const pane = page.locator('.el-tab-pane:visible').filter({ hasText: 'API Key / Token' })
  await expect(pane.getByText('API Key / Token', { exact: true })).toBeVisible()
  const secret = 'SK-SYNTHETIC-PLAYWRIGHT-NOT-REAL'
  await pane.getByPlaceholder('如：内网测试').fill('Playwright 本地环境')
  await pane.getByPlaceholder('https://example.com/api/admin-api').fill(
    'http://192.0.2.10:48081/admin-api'
  )
  const keyInput = pane.getByPlaceholder('直接输入 API Key / Token')
  await expect(keyInput).toHaveAttribute('type', 'password')
  await keyInput.fill(secret)
  await pane.getByRole('button', { name: '新增环境' }).click()
  await expect(pane.getByText('已配置', { exact: true }).first()).toBeVisible()
  const res = await request.get('/api/v1/phase10/environments')
  expect(res.status()).toBe(200)
  const text = await res.text()
  expect(text).not.toContain(secret)
  expect((await res.json()).data.items.some(
    (row: { api_key_configured: boolean }) => row.api_key_configured
  )).toBe(true)
  await pane.getByRole('button', { name: '编辑' }).first().click()
  await expect(pane.getByPlaceholder('已配置；留空表示不修改')).toHaveValue('')
})
