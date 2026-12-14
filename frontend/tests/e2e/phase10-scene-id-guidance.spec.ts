import { test, expect } from '@playwright/test'

// The isolated Playwright suite retains a synthetic database between tests.
// Inspect the actual environment state instead of assuming every test begins empty.
test('sceneId area is always visible and inactive environments give a shortcut', async ({ page, request }) => {
  await page.goto('/settings')
  await page.getByRole('tab', { name: '业务场景管理' }).click()
  const section = page.getByTestId('scene-id-section')
  await expect(section.getByText('业务场景 ID（sceneId）', { exact: true })).toBeVisible()
  const response = await request.get('/api/v1/phase10/environments')
  expect(response.status()).toBe(200)
  const environments = (await response.json()).data.items as Array<{ enabled: boolean }>
  if (environments.some(e => e.enabled)) {
    await expect(section.getByRole('textbox').first()).toBeEnabled()
    await expect(section.getByRole('button', { name: /前往.*API 环境/ })).toHaveCount(0)
  } else {
    await expect(section.getByText(/暂不能填写 sceneId。请先/)).toBeVisible()
    await expect(section.getByRole('textbox').first()).toBeDisabled()
    await expect(page.getByRole('button', { name: '新增业务场景' })).toBeDisabled()
    await section.getByRole('button', { name: /前往.*API 环境/ }).click()
    await expect(page.getByRole('tab', { name: 'API 环境' })).toHaveAttribute('aria-selected', 'true')
    await expect(page.getByPlaceholder('IDP_TEST_API_KEY')).toBeVisible()
  }
})

test('after enabled environment exists sceneId is editable', async ({ page, request }) => {
  const base = '/api/v1/phase10/environments'
  const listResponse = await request.get(base)
  expect(listResponse.status()).toBe(200)
  const existing = (await listResponse.json()).data.items as Array<{ code: string; enabled: boolean; name: string }>
  if (!existing.some(e => e.code === 'TEST')) {
    const created = await request.post(base, {
      data: { code: 'TEST', name: '合成测试环境', base_url: 'http://192.0.2.10:48081/admin-api',
              credential_env_var: 'IDP_TEST_API_KEY', enabled: true },
    })
    expect(created.status()).toBe(201)
  } else if (!existing.some(e => e.code === 'TEST' && e.enabled)) {
    const updated = await request.put(base + '/TEST', {
      data: { name: '合成测试环境', base_url: 'http://192.0.2.10:48081/admin-api',
              credential_env_var: 'IDP_TEST_API_KEY', enabled: true },
    })
    expect(updated.status()).toBe(200)
  }
  await page.goto('/settings')
  await page.getByRole('tab', { name: '业务场景管理' }).click()
  const section = page.getByTestId('scene-id-section')
  const input = section.getByRole('textbox', { name: /业务场景 ID.*TEST/ })
  await expect(input).toBeEnabled()
  await input.fill('scene-ui-fixture-001')
  await expect(input).toHaveValue('scene-ui-fixture-001')
  await expect(section.getByRole('button', { name: /前往.*API 环境/ })).toHaveCount(0)
})
