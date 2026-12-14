import { test, expect } from '@playwright/test'

test('quality analysis detects snapshot exclusions and provides issue triage', async ({ page }) => {
  test.skip(process.env.C_PLATFORM_E2E_WRITE_TESTS !== '1', '写入型集成测试只允许在隔离数据库执行')
  const demo = await page.request.post('/api/v1/annotation/demo')
  expect(demo.ok()).toBeTruthy()
  const demoData = (await demo.json()).data as { recognition_date: string }

  const list = await page.request.get(
    '/api/v1/bills?recognition_date=' + demoData.recognition_date + '&page=1&page_size=200'
  )
  expect(list.ok()).toBeTruthy()
  const items = (await list.json()).data.items as Array<{ id: string; bill_type: string | null }>
  const bill = items.find(item => item.bill_type === 'HG02-001')
  expect(bill).toBeTruthy()

  const detail = await page.request.get('/api/v1/bills/' + bill!.id + '/annotation')
  expect(detail.ok()).toBeTruthy()
  const annotation = (await detail.json()).data as { version: number }
  const saved = await page.request.put('/api/v1/bills/' + bill!.id + '/annotation', {
    data: { expected_version: annotation.version, values: {} }
  })
  expect(saved.ok()).toBeTruthy()

  const evaluation = await page.request.post('/api/v1/evaluation/tasks', {
    data: { recognition_date: demoData.recognition_date }
  })
  expect(evaluation.status()).toBe(201)
  const runId = (await evaluation.json()).data.run_id as string

  await page.goto('/quality')
  await expect(page.getByRole('heading', { name: '质量分析', exact: true })).toBeVisible()
  await page.getByRole('button', { name: '分析选中报告' }).click()
  await page.getByRole('button', { name: '执行分析', exact: true }).click()
  await expect(page.getByText(/发现 \d+ 项线索/)).toBeVisible()
  await page.getByRole('tab', { name: '问题趋势' }).click()
  await expect(page.getByText('问题发生趋势')).toBeVisible()
  await page.getByRole('tab', { name: '问题清单' }).click()
  await expect(page.getByText('质量问题清单')).toBeVisible()

  const issueRow = page.getByRole('row').filter({ hasText: '评测存在被排除账票' }).first()
  await expect(issueRow).toBeVisible()
  await issueRow.click()
  await expect(page.getByText('质量问题详情')).toBeVisible()
  await expect(page.getByText(/本次评测存在未纳入统计的账票/)).toBeVisible()
  await page.getByRole('dialog', { name: '质量问题详情' }).getByRole('tab', { name: '历史记录' }).click()
  await expect(page.getByText('评测版本：' + runId, { exact: true })).toBeVisible()

  const dataQuality = await page.request.get('/api/v1/quality/issues?category=DATA_QUALITY&page=1&page_size=100')
  expect(dataQuality.ok()).toBeTruthy()
  const issue = (await dataQuality.json()).data.items.find((item: { issue_code: string }) => item.issue_code === 'EVALUATION_EXCLUSIONS')
  expect(issue).toBeTruthy()
  const rootCause = await page.request.put('/api/v1/quality/issues/' + issue.id + '/root-cause', {
    data: { root_cause: 'DATA_QUALITY', note: '演示评测中存在被排除账票，需核查样本完整性' }
  })
  expect(rootCause.ok()).toBeTruthy()
  const fix = await page.request.post('/api/v1/quality/issues/' + issue.id + '/fixes', {
    data: { fix_type: 'DATA_PIPELINE', description: '修复演示数据导入链路的账票就绪状态', version_reference: 'pipeline-demo-v1' }
  })
  expect(fix.status()).toBe(201)

  await page.reload()
  const refreshedRow = page.getByRole('row').filter({ hasText: '评测存在被排除账票' }).first()
  await refreshedRow.click()
  await expect(page.getByText('根因分类（人工确认）')).toBeVisible()
  await page.getByRole('dialog', { name: '质量问题详情' }).getByRole('tab', { name: '修复验证' }).click()
  await expect(page.getByText('修复记录与效果验证')).toBeVisible()
  await expect(page.getByText('登记修复记录')).toBeVisible()
})
