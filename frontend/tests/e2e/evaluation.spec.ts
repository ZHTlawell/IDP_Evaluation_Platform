import { test, expect } from '@playwright/test'

test('evaluation page runs local JSON comparison and archives an immutable HTML report', async ({ page }) => {
  const demo = await page.request.post('/api/v1/annotation/demo')
  expect(demo.ok()).toBeTruthy()
  const demoData = (await demo.json()).data as { recognition_date: string }

  const listResponse = await page.request.get(
    '/api/v1/bills?recognition_date=' + demoData.recognition_date + '&page=1&page_size=200'
  )
  expect(listResponse.ok()).toBeTruthy()
  const list = (await listResponse.json()).data as { items: Array<{ id: string; bill_type: string | null }> }
  const classified = list.items.find(item => item.bill_type === 'HG02-001')
  expect(classified).toBeTruthy()

  const detailResponse = await page.request.get('/api/v1/bills/' + classified!.id + '/annotation')
  expect(detailResponse.ok()).toBeTruthy()
  const detail = (await detailResponse.json()).data as { version: number }
  const save = await page.request.put('/api/v1/bills/' + classified!.id + '/annotation', {
    data: { expected_version: detail.version, values: {} }
  })
  expect(save.ok()).toBeTruthy()

  await page.goto('/evaluation')
  await expect(page.getByRole('heading', { name: '精度评测' })).toBeVisible()
  await expect(page.getByText('字段纳入范围')).toBeVisible()
  await page.locator('.el-switch').click()
  await page.locator('.el-checkbox').filter({ hasText: '氏名' }).click()

  // Each run gets a unique name so reruns do not collide with persisted configs.
  const configName = 'E2E-姓名字段评测-' + Date.now()
  await page.getByPlaceholder('输入配置名称').fill(configName)
  const configResponsePromise = page.waitForResponse(response =>
    response.url().includes('/api/v1/evaluation/configs') &&
    response.request().method() === 'POST'
  )
  await page.getByRole('button', { name: '保存评测配置' }).click()
  const configResponse = await configResponsePromise
  expect(configResponse.status()).toBe(201)
  await expect(page.getByText('评测配置已保存')).toBeVisible()

  await page.getByRole('button', { name: '开始评测' }).click()
  await expect(page.getByRole('heading', { name: '本次评测结果' })).toBeVisible()
  await expect(page.getByRole('heading', { name: '行级统计', exact: true })).toBeVisible()
  await expect(page.getByText('表格列级精度', { exact: true })).toBeVisible()
  await expect(page.getByText('系统介入与漏检统计', { exact: true })).toBeVisible()
  await expect(page.getByText('按账票类型统计', { exact: true })).toBeVisible()
  await expect(page.getByText('TOP 10', { exact: false })).toBeVisible()
  await expect(page.getByText('95.00%', { exact: false })).toBeVisible()
  await expect(page.getByText('TP 正确检出', { exact: true })).toBeVisible()
  await expect(page.getByText(/needReview=true\/1 表示该字段需要人工复核/)).toBeVisible()
  await expect(page.getByText(/有效标记.*needReview 语义：已确认/)).toBeVisible()
  await expect(page.getByText('账票类型介入率 / 漏检率对比', { exact: true })).toBeVisible()
  await expect(page.getByText('系统介入高发字段 TOP 10 对比', { exact: true })).toBeVisible()

  const excelDownload = page.waitForEvent('download')
  await page.getByRole('button', { name: '导出 Excel' }).click()
  const excelFile = await excelDownload
  expect(excelFile.suggestedFilename()).toMatch(/\.xlsx$/)

  const popupPromise = page.waitForEvent('popup')
  await page.getByRole('button', { name: '打开离线 HTML 报告' }).click()
  const popup = await popupPromise
  await expect(popup.locator('h1')).toHaveText('IDP 精度评测报告')

  const secondEvaluation = page.waitForResponse(response =>
    response.url().includes('/api/v1/evaluation/tasks') && response.request().method() === 'POST'
  )
  await page.getByRole('button', { name: '开始评测' }).click()
  expect((await secondEvaluation).status()).toBe(201)

  await page.goto('/reports')
  await expect(page.getByRole('heading', { name: '历史报告与质量趋势' })).toBeVisible()
  await expect(page.getByRole('button', { name: '打开 HTML' }).first()).toBeVisible()
  await page.getByRole('tab', { name: '版本对比' }).click()
  await page.getByRole('button', { name: '对比两个版本' }).click()
  await expect(page.getByText('样本与计算口径一致，可以进行有效对比。')).toBeVisible()
  await expect(page.getByText('标准答案版本变化', { exact: true })).toBeVisible()
  await page.getByRole('tab', { name: '质量趋势' }).click()
  await page.getByRole('button', { name: '生成趋势' }).click()
  await expect(page.getByText(/可比版本：\d+/)).toBeVisible()
  await page.getByRole('tab', { name: '报告列表' }).click()
  const historicalDownload = page.waitForEvent('download')
  await page.getByRole('button', { name: '导出 Excel' }).first().click()
  const historicalExcel = await historicalDownload
  expect(historicalExcel.suggestedFilename()).toMatch(/\.xlsx$/)
})
