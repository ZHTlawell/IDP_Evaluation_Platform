import { test, expect } from '@playwright/test'

for (const count of [0, 1, 10, 11]) {
  test(`dataset source pagination handles ${count} files`, async ({ page }) => {
    const id = '11111111-1111-4111-8111-111111111111'
    const files = Array.from({ length: count }, (_, i) => ({
      id: String(i), relative_path: `folder/file-${String(i).padStart(3, '0')}.pdf`, size: 100
    }))
    await page.route('**/api/v1/datasets', route => route.fulfill({ json: {
      data: { items: [{ id, name: '分页边界测试', source_root: 'demo' }], total: 1 }
    }}))
    await page.route('**/api/v1/recognition/tasks', route => route.fulfill({ json: {
      data: { items: [], total: 0 }
    }}))
    await page.route('**/api/v1/datasets/*/overview', route => route.fulfill({ json: {
      data: { source_files: count, task_count: 0, report_scope_note: '', versions: [] }
    }}))
    await page.route('**/api/v1/datasets/*/files?*', route => route.fulfill({ json: {
      data: { items: files, total: count }
    }}))
    await page.goto('/datasets')
    const rows = page.locator('.file-main .el-table__body tbody tr')
    await expect(rows).toHaveCount(Math.min(count, 10))
    await expect(page.locator('.file-pagination')).toContainText(
      `第 1 / ${Math.max(1, Math.ceil(count / 10))} 页`
    )
    if (count > 10) {
      await page.locator('.file-pagination .btn-next').click()
      await expect(rows).toHaveCount(count - 10)
      await expect(page.locator('.file-pagination')).toContainText('第 2 / 2 页')
    } else {
      await expect(page.locator('.file-pagination .btn-next')).toBeDisabled()
    }
  })
}

test('dataset task table uses shared ten-row pagination', async ({ page }) => {
  const id = '11111111-1111-4111-8111-111111111111'
  const tasks = Array.from({ length: 11 }, (_, i) => ({
    task_id: `task-${i}`, dataset_id: id, recognition_date: '2026-12-01',
    mode: 'MOCK', status: 'COMPLETED'
  }))
  await page.route('**/api/v1/datasets', route => route.fulfill({ json: {
    data: { items: [{ id, name: '任务分页测试', source_root: 'demo' }], total: 1 }
  }}))
  await page.route('**/api/v1/recognition/tasks', route => route.fulfill({ json: {
    data: { items: tasks, total: 11 }
  }}))
  await page.route('**/api/v1/datasets/*/overview', route => route.fulfill({ json: {
    data: { source_files: 0, task_count: 11, report_scope_note: '', versions: [
      { recognition_date: '2026-12-01', bill_count: 0, annotated: 0,
        unannotated: 0, not_required: 0, exceptions: 0, report_count: 0 }
    ] }
  }}))
  await page.route('**/api/v1/datasets/*/files?*', route => route.fulfill({ json: {
    data: { items: [], total: 0 }
  }}))
  await page.goto('/datasets')
  await page.getByRole('tab', { name: /识别记录/ }).click()
  const taskTable = page.locator('.el-tab-pane').filter({ has: page.getByText('任务编号') }).locator('.el-table__body tbody tr')
  await expect(taskTable).toHaveCount(10)
  const pagination = page.locator('.el-tab-pane').filter({ has: page.getByText('任务编号') }).locator('.list-pagination')
  await pagination.locator('.btn-next').click()
  await expect(taskTable).toHaveCount(1)
})
