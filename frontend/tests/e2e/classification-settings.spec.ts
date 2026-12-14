import {test,expect} from '@playwright/test'

test('classification rules and reclassification remain reachable in simplified settings',async({page})=>{
 let writes=0
 page.on('request',request=>{if(['PUT','POST','PATCH','DELETE'].includes(request.method()))writes++})
 await page.goto('/settings')
 await expect(page.getByRole('heading',{name:'系统配置'})).toBeVisible()
 await page.getByRole('tab',{name:'分类规则'}).click()
 await expect(page.getByPlaceholder('例如：帳票ID')).toBeVisible()
 await expect(page.getByRole('button',{name:'新增映射'})).toBeVisible()
 await expect(page.getByText('未匹配的字段值保持未分类')).toBeVisible()
 await page.getByRole('button',{name:'版本历史'}).click()
 await expect(page.getByRole('dialog',{name:'分类规则版本历史'})).toBeVisible()
 await page.getByRole('dialog',{name:'分类规则版本历史'}).getByRole('button',{name:'Close this dialog'}).click()
 await page.getByRole('tab',{name:'高级工具'}).click()
 await page.getByRole('button',{name:'进入'}).click()
 await expect(page.getByRole('button',{name:'预览影响范围'})).toBeVisible()
 await expect(page.getByRole('button',{name:'确认执行'})).toBeDisabled()
 expect(writes).toBe(0)
})
