import { test, expect } from '@playwright/test'

test('local folder picker browses, previews and fills relative path', async ({page}) => {
  await page.route('**/api/v1/datasets', r=>r.fulfill({json:{data:{items:[],total:0}}}))
  await page.route('**/api/v1/recognition/tasks', r=>r.fulfill({json:{data:{items:[],total:0}}}))
  await page.route('**/api/v1/datasets/browse?*', r=>{
    const path=new URL(r.request().url()).searchParams.get('path')??''
    const data=path==='batch'?{path:'batch',directories:[],files:[{name:'a.pdf',path:'batch/a.pdf',size:123}]}:{path:'',directories:[{name:'batch',path:'batch'}],files:[]}
    return r.fulfill({json:{data}})
  })
  await page.goto('/datasets')
  await page.getByRole('button',{name:'新增测试集'}).click()
  await page.getByText('平台暂存目录（兼容旧数据）').click()
  await page.getByTestId('browse-folders').click()
  await expect(page.getByRole('dialog',{name:'选择本地暂存目录'})).toBeVisible()
  await page.getByRole('button',{name:'📁 batch'}).click()
  await expect(page.getByText('a.pdf',{exact:true})).toBeVisible()
  await page.getByRole('button',{name:'选择此目录'}).click()
  await expect(page.getByRole('dialog',{name:'新增测试集'}).getByPlaceholder('例如 demo')).toHaveValue('batch')
})

test('registered local folder cannot be selected again', async ({page}) => {
  await page.route('**/api/v1/datasets', r=>r.fulfill({json:{data:{items:[{id:'demo',name:'已有测试集',source_root:'demo'}],total:1}}}))
  await page.route('**/api/v1/datasets/demo/files?*', r=>r.fulfill({json:{data:{items:[],total:0}}}))
  await page.route('**/api/v1/recognition/tasks', r=>r.fulfill({json:{data:{items:[],total:0}}}))
  await page.goto('/datasets')
  await page.getByRole('button',{name:'新增测试集'}).click()
  const modal=page.getByRole('dialog',{name:'新增测试集'})
  await modal.getByText('平台暂存目录（兼容旧数据）').click()
  await modal.getByPlaceholder('例如 demo').fill('demo')
  await expect(modal.getByText('该目录已登记为测试集')).toBeVisible()
  await expect(modal.getByRole('button',{name:'登记'})).toBeDisabled()
})

test('native folder selection fills absolute path and creates a local dataset', async ({page}) => {
  await page.route('**/api/v1/datasets', async route => {
    if (route.request().method() === 'POST') {
      const body=route.request().postDataJSON()
      expect(body.source_kind).toBe('LOCAL_DIRECTORY')
      expect(body.source_root).toBe('D:\\LocalInput\\HG02-001')
      return route.fulfill({json:{data:{id:'native-test',name:body.name,source_root:body.source_root,source_kind:body.source_kind}}})
    }
    return route.fulfill({json:{data:{items:[],total:0}}})
  })
  await page.route('**/api/v1/recognition/tasks', r=>r.fulfill({json:{data:{items:[],total:0}}}))
  await page.route('**/api/v1/datasets/pick-local-folder', r=>r.fulfill({json:{data:{path:'D:\\LocalInput\\HG02-001',cancelled:false}}}))
  await page.goto('/datasets')
  await page.getByRole('button',{name:'新增测试集'}).click()
  const modal=page.getByRole('dialog',{name:'新增测试集'})
  await modal.getByTestId('native-folder-picker').click()
  await expect(modal.getByPlaceholder('例如 D:\\IDP测试集\\HG02-001')).toHaveValue('D:\\LocalInput\\HG02-001')
  await modal.getByRole('textbox',{name:'测试集名称'}).fill('local files')
  await modal.getByRole('button',{name:'登记'}).click()
})

test('cancel native picker retains any existing directory value', async ({page}) => {
  await page.route('**/api/v1/datasets', r=>r.fulfill({json:{data:{items:[],total:0}}}))
  await page.route('**/api/v1/recognition/tasks', r=>r.fulfill({json:{data:{items:[],total:0}}}))
  await page.route('**/api/v1/datasets/pick-local-folder', r=>r.fulfill({json:{data:{path:null,cancelled:true}}}))
  await page.goto('/datasets')
  await page.getByRole('button',{name:'新增测试集'}).click()
  const modal=page.getByRole('dialog',{name:'新增测试集'})
  await modal.getByPlaceholder('例如 D:\\IDP测试集\\HG02-001').fill('C:\\LocalFixture')
  await modal.getByTestId('native-folder-picker').click()
  await expect(modal.getByPlaceholder('例如 D:\\IDP测试集\\HG02-001')).toHaveValue('C:\\LocalFixture')
})
