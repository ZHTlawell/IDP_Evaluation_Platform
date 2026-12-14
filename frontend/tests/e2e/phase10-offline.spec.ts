import { test, expect } from '@playwright/test'

test('Phase 10 offline UI prepares task and allocates batches without uploading', async ({ page, request }) => {
  const base = '/api/v1/phase10'
  const bill = await request.post(base + '/bill-types', { data: {
    code: 'HG02-001', name: '合成账票类型',
  } })
  expect(bill.status()).toBe(201)
  const known = await request.get(base + '/environments')
  expect(known.status()).toBe(200)
  const environments = (await known.json()).data.items as Array<{ code: string; enabled: boolean }>
  if (!environments.some(row => row.code === 'TEST')) {
    const env = await request.post(base + '/environments', { data: {
      code: 'TEST', name: '本机离线验收', base_url: 'http://192.0.2.10:48081/admin-api',
      credential_env_var: 'IDP_TEST_API_KEY',
    } })
    expect(env.status()).toBe(201)
  } else {
    expect(environments.find(row => row.code === 'TEST')?.enabled).toBe(true)
  }
  const scene = await request.post(base + '/scenes', { data: {
    name: 'Phase 10 浏览器验收场景',
    bill_type_codes: ['HG02-001'],
    environment_scene_ids: { TEST: 'scene-ui-offline-001' },
  } })
  expect(scene.status()).toBe(201)
  const demo = await request.post('/api/v1/datasets/demo')
  expect(demo.status()).toBe(201)
  const datasetId = (await demo.json()).data.id
  const scanned = await request.post('/api/v1/datasets/' + datasetId + '/scan')
  expect(scanned.status()).toBe(200)

  let externalRequests = 0
  await page.route('**/ai/open/v1/idp/**', route => {
    externalRequests += 1
    return route.abort()
  })
  await page.goto('/recognition?dataset_id=' + datasetId + '&recognition_date=2026-12-08')
  await expect(page.getByText('真实 IDP 未启用')).toBeVisible()
  await expect(page.getByText('API 识别任务配置')).toBeVisible()
  const save = page.getByRole('button', { name: '保存 API 任务配置（不上传）' })
  await expect(save).toBeEnabled()
  await save.click()
  await expect(page.getByRole('button', { name: '准备 API 任务' })).toBeEnabled()
  await page.getByRole('button', { name: '准备 API 任务' }).click()
  const allocate = page.getByRole('button', { name: '生成上传批次（不上传）' })
  await expect(allocate).toBeEnabled()
  await allocate.click()
  await expect(page.getByText('INTENT', { exact: true })).toHaveCount(2)
  await expect(page.getByText('未上传', { exact: true })).toHaveCount(2)

  const planList = await request.get(base + '/api-tasks')
  expect(planList.status()).toBe(200)
  const plans = (await planList.json()).data.items
  expect(plans).toHaveLength(1)
  const batchList = await request.get(base + '/api-tasks/' + plans[0].task_id + '/upload-batches')
  expect(batchList.status()).toBe(200)
  const batches = (await batchList.json()).data
  expect(batches.total).toBe(2)
  expect(batches.external_calls).toBe(0)
  expect(batches.execution_enabled).toBe(false)
  expect(batches.items.map((b: { status: string }) => b.status)).toEqual(['INTENT', 'INTENT'])
  expect(externalRequests).toBe(0)
})
