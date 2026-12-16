import { test, expect } from '@playwright/test'

const id = '11111111-1111-4111-8111-111111111111'
const candidateSet = [
  { model: 'gemini-3.6-flash', value: '2026/06/21' },
  { model: 'gemini-3.7-flash', value: '' },
  { model: 'gemini-3.7-flash', value: '2026/06/27' },
]
test('only-review toggle, multiple-model options, blank choice and table filtering', async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 950 })
  const errors: string[] = []
  page.on('pageerror', e => errors.push(e.message))
  let writes = 0
  await page.route('**/api/v1/**', async route => {
    const url = new URL(route.request().url()).pathname
    if (route.request().method() !== 'GET') {
      writes++
      await route.fulfill({ status: 405, json: { detail: 'mock only' } })
      return
    }
    let data: unknown = { items: [], total: 0 }
    if (url === '/api/v1/bills') data = {
      items: [{ id, stem: 'claim_D1', bill_type: 'HG02-001',
        classification_state: 'CLASSIFIED', annotation_state: 'UNANNOTATED',
        ready: true, recognition_date: '2026-12-09', source_relative_path: 'claim.pdf',
        has_exception: false, version: 0 }], total: 1,
    }
    if (url === '/api/v1/bills/summary') data = {
      total: 1, annotated: 0, unannotated: 1, not_required: 0, exceptions: 0,
    }
    if (url === '/api/v1/phase10/bill-types') data = { items: [] }
    if (url === '/api/v1/bills/' + id + '/annotation') data = {
      id, stem: 'claim_D1', bill_type: 'HG02-001', classification_state: 'CLASSIFIED',
      annotation_state: 'UNANNOTATED', ready: true, recognition_date: '2026-12-09',
      source_relative_path: 'claim.pdf', source: 'RESULT_JSON', version: 0,
      images: [], blocked_reason: null, is_mock: true,
      fields: [
        { key: 'name:請求日', name: '請求日', value: '2026/06/21', needReview: true, candidates: candidateSet },
        { key: 'name:請求番号', name: '請求番号', value: '00123', needReview: false,
          candidates: [{ model: 'single-model', value: '00123' }] },
        { key: 'name:備考', name: '備考', value: 'memo', needReview: false, candidates: [] },
      ],
      tables: [{
        table_key: 'table:0:明細', tableName: '明細',
        columns: ['診療日', '金額'], editable: true, blocked_reason: null,
        deleted_rows: [], rows: [
          { row_id: 'R001', row_kind: 'ORIGINAL',
            cells: { '診療日': '2026-11-01', '金額': '100' },
            review_columns: ['診療日'],
            candidates: { '診療日': [
              { model: 'model-A', value: '2026-11-01' }, { model: 'model-B', value: '' }],
              '金額': [] } },
          { row_id: 'R002', row_kind: 'ORIGINAL',
            cells: { '診療日': '2026-11-02', '金額': '200' },
            review_columns: [], candidates: { '診療日': [], '金額': [] } },
        ],
      }],
    }
    await route.fulfill({ json: { data } })
  })
  await page.goto('/annotation')
  await expect(page.locator('.field-row')).toHaveCount(3)
  const target = page.locator('.field-row').filter({ hasText: '請求日' })
  await target.locator('textarea').click()
  await expect(page.locator('.model-candidate:visible')).toHaveCount(3)
  await expect(page.locator('.model-candidate:visible').nth(1)).toContainText('____')
  await expect(page.locator('.model-candidate:visible').nth(1)).toContainText('gemini-3.7-flash')
  await page.locator('.model-candidate:visible').nth(1).click()
  await expect(target.locator('textarea')).toHaveValue('')
  await expect(page.locator('.model-candidate:visible')).toHaveCount(0)
  await target.locator('textarea').click()
  await expect(page.locator('.model-candidate:visible')).toHaveCount(3)
  await page.locator('.review-toolbar .el-switch').first().click()
  await expect(page.locator('.field-row')).toHaveCount(1)
  await page.getByRole('button', { name: /表格字段/ }).click()
  await expect(page.locator('.el-table__body-wrapper tbody tr')).toHaveCount(1)
  await page.locator('.review-table-cell input').first().click()
  await expect(page.locator('.model-candidate:visible')).toHaveCount(2)
  await expect(page.locator('.model-candidate:visible').last()).toContainText('model-B')
  await page.locator('.model-candidate:visible').last().click()
  await expect(page.locator('.review-table-cell input').first()).toHaveValue('')
  await page.locator('.review-toolbar .el-switch').first().click()
  await expect(page.locator('.el-table__body-wrapper tbody tr')).toHaveCount(2)
  expect(writes).toBe(0)
  expect(errors).toEqual([])
  await page.screenshot({ path: 'test-results/review-model-candidates.png', fullPage: false })
})
