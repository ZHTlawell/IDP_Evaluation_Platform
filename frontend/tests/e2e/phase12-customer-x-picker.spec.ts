import { expect, test } from '@playwright/test'

test('one-click recognition explicitly enables authorized X picker and keeps source kind', async ({ page }) => {
  let pickerUrl = ''
  await page.route('**/api/v1/**', async route => {
    const url = new URL(route.request().url())
    let data: unknown = { items: [], total: 0 }
    if (url.pathname.endsWith('/phase10/environments')) data = {
      items: [{ code: 'TEST', name: 'Synthetic TEST', enabled: true }]
    }
    if (url.pathname.endsWith('/phase10/scenes')) data = { items: [] }
    if (url.pathname.endsWith('/phase118/runtime')) data = {
      live_api_enabled: false, customer_source_enabled: true
    }
    if (url.pathname.endsWith('/datasets/pick-local-folder')) {
      pickerUrl = url.toString()
      data = { path: 'X:\\synthetic\\claims', cancelled: false, source_kind: 'CUSTOMER_X' }
    }
    await route.fulfill({ json: { data } })
  })
  await page.goto('/recognition')
  await page.getByText('客户 X 盘（授权只读，21:00 前）', { exact: true }).click()
  await page.getByRole('button', { name: '选择目录' }).click()
  await expect.poll(() => pickerUrl).toContain('allow_customer=true')
  await expect(page.getByPlaceholder(/授权目录/)).toHaveValue('X:\\synthetic\\claims')
  await page.getByText('本机目录', { exact: true }).click()
  await expect(page.getByPlaceholder(/本机文件夹/)).toHaveValue('')
})
