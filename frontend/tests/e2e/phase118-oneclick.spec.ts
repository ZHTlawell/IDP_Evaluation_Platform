import { expect, test } from '@playwright/test'

test('Phase 11.8 safe one-click setup remains functional on streamlined UI', async ({ page }) => {
  let postCount = 0
  await page.route('**/api/v1/**', async route => {
    const endpoint = new URL(route.request().url()).pathname
    if (route.request().method() === 'POST') {
      postCount++
      await route.fulfill({ json: { data: {} } })
      return
    }
    let data: unknown = { items: [], total: 0 }
    if (endpoint.endsWith('/phase10/environments')) data={items:[{code:'TEST',name:'测试环境',enabled:true}]}
    if (endpoint.endsWith('/phase10/scenes')) data={items:[{
      id:'00000000-0000-0000-0000-000000000010',name:'单一测试场景',enabled:true,
      environment_scene_ids:{TEST:'scene-fixture'}
    }]}
    if (endpoint.endsWith('/phase118/runtime')) data={live_api_enabled:true,customer_source_enabled:false}
    if (endpoint.endsWith('/health')) data={status:'ok'}
    await route.fulfill({ json: { data } })
  })
  await page.goto('/recognition')
  await expect(page.getByRole('region', { name: '一键自动识别' })).toBeVisible()
  const start=page.getByRole('button',{name:'开始识别'})
  await expect(start).toBeDisabled()
  await page.getByPlaceholder('选择本机文件夹，也可以直接输入路径').fill('D:\\IDP测试集\\测试样本')
  await expect(page.getByRole('region', { name: '一键自动识别' }).getByText('单一测试场景')).toBeVisible()
  await expect(start).toBeEnabled()
  expect(postCount).toBe(0)
})
