import { expect, test } from '@playwright/test'

test('Phase 13 logs page filters safe local events and keeps server pagination', async ({ page }) => {
  const queries:string[] = []
  await page.route('**/api/v1/**', async route => {
    const url = new URL(route.request().url())
    if (url.pathname === '/api/v1/system/logs') {
      queries.push(url.search)
      const match = url.searchParams.get('task_id') === 'task-synthetic-13'
      return route.fulfill({ json: { data: {
        items: match ? [{
          timestamp:'2026-12-15T02:03:04.000+00:00',level:'ERROR',
          module:'idp_api',event:'upload_unknown',
          task_id:'task-synthetic-13',batch_id:'batch-synthetic-13',
          error_code:'SSL_ERROR',stage:'upload',status:'UPLOAD_UNKNOWN'
        }] : [],
        total:match?1:0,page:Number(url.searchParams.get('page')||1),
        page_size:10,truncated:false
      } } })
    }
    if (url.pathname === '/api/v1/phase118/runtime') {
      return route.fulfill({ json: { data: { live_api_enabled:false } } })
    }
    if (url.pathname === '/api/v1/health') {
      return route.fulfill({ json: { data: { status:'ok' } } })
    }
    return route.fulfill({ json:{ data:{} } })
  })
  await page.goto('/logs?task_id=task-synthetic-13')
  await expect(page.getByTestId('system-logs-view')).toBeVisible()
  await expect(page.getByText('SSL_ERROR')).toBeVisible()
  await expect(page.getByText('UPLOAD_UNKNOWN', { exact:true })).toBeVisible()
  await expect.poll(() => queries.some(q => q.includes('task_id=task-synthetic-13') &&
                                         q.includes('page_size=10'))).toBeTruthy()
  await page.getByPlaceholder('批次 ID').fill('batch-synthetic-13')
  await page.getByRole('button', { name:'查询' }).click()
  await expect.poll(() => queries.some(q => q.includes('batch_id=batch-synthetic-13'))).toBeTruthy()
  await expect(page.getByText('日志不包含 API Key')).toBeVisible()
})
