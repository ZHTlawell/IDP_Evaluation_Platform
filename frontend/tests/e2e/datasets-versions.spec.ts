import { test, expect } from '@playwright/test'

test('dataset overview shows persisted date versions and links to scoped pages', async ({page}) => {
  const id='11111111-1111-4111-8111-111111111111'
  await page.route('**/api/v1/datasets', r=>r.fulfill({json:{data:{items:[{id,name:'示例测试集',source_root:'demo'}],total:1}}}))
  await page.route('**/api/v1/recognition/tasks', r=>r.fulfill({json:{data:{items:[{task_id:'22222222-2222-4222-8222-222222222222',dataset_id:id,recognition_date:'2026-12-03',mode:'MOCK',status:'MOCK_COMPLETED'}],total:1}}}))
  await page.route('**/api/v1/datasets/*/files?*', r=>r.fulfill({json:{data:{items:[],total:0}}}))
  await page.route('**/api/v1/datasets/*/overview', r=>r.fulfill({json:{data:{source_files:0,task_count:1,report_scope_note:'Only scoped reports count',versions:[{recognition_date:'2026-12-03',bill_count:3,annotated:2,unannotated:1,not_required:0,ready_bills:3,exceptions:1,report_count:1}]}}}))
  await page.goto('/datasets')
  await expect(page.getByText('识别日期版本')).toBeVisible()
  await expect(page.locator('.dataset-metrics > div').filter({hasText:'账票数'})).toContainText('3')
  await expect(page.locator('.dataset-metrics > div').filter({hasText:'已标注'})).toContainText('2')
  await expect(page.getByRole('link',{name:'2. 标准答案'})).toHaveAttribute('href',new RegExp('dataset_id='+id))
  await expect(page.getByRole('link',{name:'3. 精度评测'})).toHaveAttribute('href',new RegExp('recognition_date=2026-12-03'))
})


test('dataset report tab shows only explicitly scoped snapshot reports', async ({page}) => {
  const id='11111111-1111-4111-8111-111111111111'
  const runId='33333333-3333-4333-8333-333333333333'
  await page.route('**/api/v1/datasets', r=>r.fulfill({json:{data:{items:[{id,name:'报告测试集',source_root:'demo'}],total:1}}}))
  await page.route('**/api/v1/recognition/tasks', r=>r.fulfill({json:{data:{items:[],total:0}}}))
  await page.route('**/api/v1/datasets/*/files?*', r=>r.fulfill({json:{data:{items:[],total:0}}}))
  await page.route('**/api/v1/datasets/*/overview', r=>r.fulfill({json:{data:{source_files:0,task_count:0,report_scope_note:'',versions:[{recognition_date:'2026-12-03',bill_count:1,annotated:1,unannotated:0,not_required:0,ready_bills:1,exceptions:0,report_count:1}]}}}))
  await page.route('**/api/v1/datasets/*/reports?*', r=>r.fulfill({json:{data:{items:[{run_id:runId,recognition_date:'2026-12-03',bill_count:1,status:'SUCCEEDED',rule_version:'3.6.0',created_at:'2026-12-03T10:00:00Z'}],total:1}}}))
  await page.goto('/datasets')
  await page.getByRole('tab',{name:'评测报告（1）'}).click()
  await expect(page.getByText(runId,{exact:true})).toBeVisible()
  await expect(page.getByRole('button',{name:'打开报告'})).toBeVisible()
})
