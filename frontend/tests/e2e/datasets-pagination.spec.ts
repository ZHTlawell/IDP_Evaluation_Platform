import { test, expect } from '@playwright/test'

test('dataset source table paginates and resets page after search', async ({ page }) => {
  const id = '11111111-1111-4111-8111-111111111111'
  await page.route('**/api/v1/datasets', r => r.fulfill({ json: {
    data: { items: [{id,name:'分页测试集',source_root:'demo'}], total:1 }
  }}))
  await page.route('**/api/v1/recognition/tasks', r => r.fulfill({json:{data:{items:[],total:0}}}))
  await page.route('**/api/v1/datasets/*/overview', r => r.fulfill({json:{
    data:{source_files:121,task_count:0,report_scope_note:'',versions:[]}
  }}))
  await page.route('**/api/v1/datasets/*/files?*', r=>{
    const params = new URL(r.request().url()).searchParams
    const number = Number(params.get('page'))
    const all = Array.from({length:121},(_,i)=>({
      id:String(i),relative_path:`folder/file-${String(i).padStart(3,'0')}.pdf`,size:100
    }))
    const start=(number-1)*200
    return r.fulfill({json:{data:{items:all.slice(start,start+200),total:121}}})
  })
  await page.goto('/datasets')
  await expect(page.locator('.file-main .el-table__body tbody tr')).toHaveCount(10)
  await expect(page.getByText('file-000.pdf',{exact:true})).toBeVisible()
  await page.locator('.file-pagination .btn-next').click()
  await expect(page.getByText('file-010.pdf',{exact:true})).toBeVisible()
  await expect(page.getByText('file-000.pdf',{exact:true})).toHaveCount(0)
  await page.getByPlaceholder('搜索文件').fill('file-001')
  await expect(page.getByText('file-001.pdf',{exact:true})).toBeVisible()
  await expect(page.locator('.file-pagination')).toContainText('第 1 / 1 页')
})
