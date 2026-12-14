import { test, expect } from '@playwright/test'

test('Phase 10.11 scene default and per-file routing UI (offline)', async ({ page, request }) => {
  const prefix = '/api/v1/phase10'
  const typeCode = 'UI11-001'
  const bill = await request.post(prefix + '/bill-types', { data: {
    code: typeCode, name: 'Phase 10.11 合成账票'
  } })
  expect(bill.status()).toBe(201)
  const availableEnvs = (await (await request.get(prefix + '/environments')).json()).data.items
  if (!availableEnvs.some((e: { code: string }) => e.code === 'TEST')) {
    const env = await request.post(prefix + '/environments', { data: {
      code: 'TEST', name: '本机离线测试',
      base_url: 'http://192.0.2.10:48081/admin-api',
      credential_env_var: 'IDP_TEST_API_KEY',
    } })
    expect(env.status()).toBe(201)
  }
  const scenes: Array<{ id: string; name: string; remote: string }> = []
  for (const [name, remote] of [
    ['UI11 默认场景', 'ui11-default-001'],
    ['UI11 备用场景', 'ui11-alternate-002'],
  ]) {
    const resp = await request.post(prefix + '/scenes', { data: {
      name, bill_type_codes: [typeCode], environment_scene_ids: { TEST: remote },
    } })
    expect(resp.status()).toBe(201)
    scenes.push({ ...((await resp.json()).data as { id: string }), name, remote })
  }
  let externalCalls = 0
  await page.route('**/ai/open/v1/idp/**', route => {
    externalCalls++
    return route.abort()
  })
  await page.goto('/settings')
  await page.getByRole('tab', { name: '账票默认场景' }).click()
  const pane = page.locator('.el-tab-pane:visible').filter({ hasText: '当前默认场景' })
  const selects = pane.locator('.el-select')
  await selects.nth(0).click()
  await page.locator('.el-select-dropdown__item:visible').filter({ hasText: typeCode }).first().click()
  await selects.nth(1).click()
  await page.locator('.el-select-dropdown__item:visible').filter({ hasText: 'TEST' }).first().click()
  await selects.nth(2).click()
  await page.locator('.el-select-dropdown__item:visible').filter({ hasText: scenes[0]!.name }).first().click()
  await pane.getByRole('button', { name: '保存默认场景' }).click()
  await expect(pane.getByText('当前默认场景：' + scenes[0]!.name, { exact: false })).toBeVisible()

  const demo = await request.post('/api/v1/datasets/demo')
  expect(demo.status()).toBe(201)
  const datasetId = (await demo.json()).data.id
  expect((await request.post('/api/v1/datasets/' + datasetId + '/scan')).status()).toBe(200)

  await page.goto('/recognition?dataset_id=' + datasetId + '&recognition_date=2026-12-07')
  const panel = page.locator('section.phase2-panel').filter({ hasText: 'API 识别任务配置' }).first()
  await expect(panel.getByText('API 识别任务配置')).toBeVisible()
  await panel.getByText('按账票类型自动匹配默认业务场景（可针对单文件切换）').click()
  const table = panel.locator('.el-table').filter({ hasText: '本次账票类型' }).first()
  const rows = table.locator('tbody tr')
  await expect(rows).toHaveCount(2)
  for (const row of await rows.all()) {
    const combo = row.getByRole('combobox').first()
    await combo.click()
    await expect(combo).toHaveAttribute('aria-expanded', 'true')
    const popup = await combo.getAttribute('aria-controls')
    expect(popup).toBeTruthy()
    const item = page.locator('#' + popup).getByRole('option', { name: new RegExp(typeCode) })
    await expect(item).toBeVisible({ timeout: 4000 })
    await item.click({ timeout: 4000 })
    await expect(row).toContainText(typeCode)
    await page.keyboard.press('Escape')
  }
  await rows.nth(0).locator('.el-select').nth(1).click()
  await page.locator('.el-select-dropdown__item:visible').filter({ hasText: scenes[1]!.name }).first().click()
  await panel.getByRole('button', { name: '预览文件与业务场景匹配（不上传）' }).click()
  await expect(table.getByText(scenes[0]!.remote, { exact: true })).toBeVisible()
  await expect(table.getByText(scenes[1]!.remote, { exact: true })).toBeVisible()
  await panel.getByRole('button', { name: '保存 API 任务配置（不上传）' }).click()
  await expect.poll(async () => {
    const draftData = (await (await request.get(prefix + '/drafts')).json()).data
    return draftData.items.some((d: { recognition_date: string; snapshot: { routing_mode?: string } }) =>
      d.recognition_date === '2026-12-07' && d.snapshot.routing_mode === 'AUTO')
  }, { timeout: 10000 }).toBe(true)
  const draftData = (await (await request.get(prefix + '/drafts')).json()).data
  const targetDraft = draftData.items.find((d: { recognition_date: string; snapshot: { routing_mode?: string } }) =>
    d.recognition_date === '2026-12-07' && d.snapshot.routing_mode === 'AUTO')
  expect(targetDraft).toBeTruthy()
  expect(targetDraft.snapshot.file_routes).toHaveLength(2)
  const prepare = await request.post(prefix + '/drafts/' + targetDraft.id + '/prepare')
  expect(prepare.status()).toBe(201)
  const taskId = (await prepare.json()).data.task_id
  const taskData = (await (await request.get(prefix + '/api-tasks')).json()).data
  const task = taskData.items.find((p: { task_id: string }) => p.task_id === taskId)
  expect(task).toBeTruthy()
  expect(task.snapshot.file_routes).toHaveLength(2)
  const result = await request.post(prefix + '/api-tasks/' + taskId + '/upload-batches/plan')
  expect(result.status()).toBe(201)
  const batches = (await (await request.get(
    prefix + '/api-tasks/' + taskId + '/upload-batches')).json()).data
  expect(batches.total).toBe(2)
  expect(new Set(batches.items.map((b: { scene_id: string }) => b.scene_id))).toEqual(
    new Set(scenes.map(scene => scene.remote)))
  expect(batches.external_calls).toBe(0)
  expect(externalCalls).toBe(0)
})
