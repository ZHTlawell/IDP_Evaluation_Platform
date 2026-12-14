import { test, expect } from '@playwright/test'

const taskId = '72bcaed5-1ace-4545-949b-e149a77d82b7'

test('interrupted poll recovery requires confirmation and never sends upload/export', async ({ page }) => {
  const writes: string[] = []
  let state = 'BLOCKED'
  await page.route('**/api/v1/**', async route => {
    const url = new URL(route.request().url())
    const path = url.pathname
    if (route.request().method() === 'POST') {
      writes.push(path)
      if (path.endsWith('/schedule/recover-poll')) state = 'PAUSED'
      await route.fulfill({ json: { data: { status: state } } })
      return
    }
    let data: unknown = { items: [], total: 0 }
    if (path.endsWith('/phase10/environments')) data = { items: [{ code: 'TEST', name: '测试环境', enabled: true }] }
    if (path.endsWith('/phase118/tasks')) data = { items: [{
      task_id: taskId, dataset_name: '中断轮询任务', recognition_date: '2026-12-14',
      environment_code: 'TEST', status: state, stored_status: state,
      last_action: 'poll', last_result: state === 'BLOCKED' ? 'INTERRUPTED_STEP_RECONCILE' : 'SAFE_POLL_RECONCILED',
      in_flight: false, batches: 1, uploaded: 1, queued_batches: 0,
      environment_active_batches: 1, max_active_batches: 5,
      file_total: 1, file_imported: 0, blocked_batches: 0,
      manual_reconciliation: false, exports: 0, verified: 0,
    }] }
    await route.fulfill({ json: { data } })
  })
  await page.goto('/recognition')
  const recover = page.getByRole('button', { name: '恢复轮询', exact: true })
  await expect(recover).toBeVisible()
  await recover.click()
  await expect(page.getByText('安全恢复中断轮询', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: '取消', exact: true }).last().click()
  expect(writes).toEqual([])
  await recover.click()
  await page.getByRole('button', { name: '恢复到暂停' }).click()
  await expect.poll(() => writes.length).toBe(1)
  expect(writes).toEqual(['/api/v1/phase11/api-tasks/' + taskId + '/schedule/recover-poll'])
  await expect(page.getByRole('button', { name: '继续', exact: true })).toBeVisible()
})
