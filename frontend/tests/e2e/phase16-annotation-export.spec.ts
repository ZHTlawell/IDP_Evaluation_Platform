import { test, expect } from '@playwright/test'

test('compact annotation export uses latest folder scope and supports both entries in focus mode', async ({page}) => {
  const id = '11111111-1111-4111-8111-111111111111'
  const dataset = '22222222-2222-4222-8222-222222222222'
  const bill = {id, stem:'claim_D1', bill_type:'HG02-001', classification_state:'CLASSIFIED',
    annotation_state:'ANNOTATED', ready:true, version:1, recognition_date:'2026-12-15', source_relative_path:'folder/claim.pdf'}
  let scopes:any[] = []
  let requests:any[] = []
  await page.route('**/api/v1/**', async route => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith('/exports/preview')) {
      const scope = route.request().postDataJSON()
      scopes.push(scope)
      return route.fulfill({json:{data:{name:scope.bill_id?'claim_D1':'folder',eligible:scope.bill_id?1:46,total:47,skipped:scope.bill_id?0:1}}})
    }
    if (path.endsWith('/annotation/exports')) {
      requests.push(route.request().postDataJSON())
      return route.fulfill({status:200, headers:{'content-type':'application/zip','content-disposition':"attachment; filename*=UTF-8''answers.zip",'x-exported-count':'46'}, body:'synthetic zip response'})
    }
    let data:any={items:[],total:0}
    if (path === '/api/v1/bills') data={items:[bill],total:10}
    if (path === '/api/v1/bills/summary') data={total:10,annotated:1,unannotated:9,not_required:0,exceptions:0}
    if (path === '/api/v1/bills/folders') data={items:[{dataset_id:dataset,dataset_name:'demo_20261215',recognition_date:'2026-12-15',total:47,folders:[{label:'folder',path:'folder',total:47,children:[]}]}]}
    if (path.endsWith('/annotation')) data={...bill,source:'STANDARD_ANSWER',images:[],fields:[{key:'field1',name:'氏名',value:'original',needReview:false,candidates:[]}],tables:[]}
    return route.fulfill({json:{data}})
  })
  await page.goto('/annotation')
  await expect(page.getByRole('button',{name:'导出当前文件夹',exact:true})).toBeDisabled()
  await page.locator('.folder-select-area .el-select').click()
  await page.locator('.el-tree-node__content').filter({hasText:'demo_20261215 (47)'}).locator('.el-tree-node__expand-icon').click()
  await page.getByText('folder (47)',{exact:true}).click()
  await expect(page.getByRole('button',{name:'导出当前文件夹',exact:true})).toBeEnabled()
  await page.getByRole('button',{name:'导出当前文件夹',exact:true}).click()
  const dialog=page.getByRole('dialog',{name:'导出标准答案'})
  await expect(dialog.getByText('46 份',{exact:true})).toBeVisible()
  expect(scopes[0]).toEqual({dataset_id:dataset,folder_path:'folder'})
  const object=await dialog.locator('.export-object').boundingBox()
  const count=await dialog.locator('.export-count').boundingBox()
  expect(Math.abs(object!.y-count!.y)).toBeLessThan(3)
  await expect(dialog.locator('.export-options').getByRole('checkbox')).toHaveCount(4)
  for (const label of ['JSON','Excel','导出图','原始文件']) await expect(dialog.getByRole('checkbox',{name:label,exact:true})).toBeChecked()
  await dialog.getByText('JSON',{exact:true}).click()
  await dialog.getByText('Excel',{exact:true}).click()
  await expect(dialog.getByRole('button',{name:'确认导出'})).toBeDisabled()
  await dialog.getByText('Excel',{exact:true}).click()
  await dialog.getByText('原始文件',{exact:true}).click()
  const download=page.waitForEvent('download')
  await dialog.getByRole('button',{name:'确认导出'}).click()
  expect((await download).suggestedFilename()).toBe('answers.zip')
  expect(requests[0]).toEqual({dataset_id:dataset,folder_path:'folder',json_format:false,excel:true,images:true,original:false})
  await expect(dialog).toBeHidden()
  await page.getByRole('button',{name:'专注标注',exact:true}).click()
  await page.locator('.field-panel textarea').first().fill('unsaved')
  await page.getByRole('button',{name:'导出当前账票',exact:true}).click()
  await expect(dialog.getByText('1 份',{exact:true})).toBeVisible()
  await expect(dialog.getByText('当前账票有未保存修改，本次仅导出已保存版本。')).toBeVisible()
  await expect(dialog.getByRole('button',{name:'导出已保存版本'})).toBeEnabled()
  expect(scopes[1]).toEqual({bill_id:id})
  await dialog.getByRole('button',{name:'取消'}).click()
  await expect(page.locator('.field-panel textarea').first()).toHaveValue('unsaved')
})
