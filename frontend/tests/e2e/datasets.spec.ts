import { test, expect } from '@playwright/test'
test('dataset management displays registered datasets', async ({page}) => {
 await page.route('**/api/v1/datasets', r=>r.fulfill({json:{data:{items:[{id:'demo',name:'测试集示例',source_root:'demo'}],total:1}}}))
 await page.route('**/api/v1/datasets/demo/files?*', r=>r.fulfill({json:{data:{items:[{id:'f1',relative_path:'folder/a.pdf',size:100}],total:1}}}))
 await page.route('**/api/v1/recognition/tasks', r=>r.fulfill({json:{data:{items:[],total:0}}}))
 await page.goto('/datasets')
 await expect(page.getByRole('heading',{name:'测试集管理'})).toBeVisible()
 await expect(page.getByText('测试集示例',{exact:true}).first()).toBeVisible()
 await expect(page.getByText('a.pdf',{exact:true})).toBeVisible()
})
