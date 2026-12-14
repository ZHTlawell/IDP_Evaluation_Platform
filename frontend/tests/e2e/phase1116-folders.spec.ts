import {test,expect} from '@playwright/test'
const a='11111111-1111-4111-8111-111111111111'
const b='22222222-2222-4222-8222-222222222222'
const ds='33333333-3333-4333-8333-333333333333'
const date='2026-12-09'
test('folder tree selection updates bill list and summary, guards unsaved draft',async({page})=>{
  await page.setViewportSize({width:1600,height:950})
  const queries:string[]=[]
  let writes=0
  const errors:string[]=[]
  page.on('pageerror',e=>errors.push(e.message))
  await page.route('**/api/v1/**',async route=>{
    if(route.request().method()!=='GET'){
      writes++;await route.fulfill({status:405,json:{detail:'read-only'}});return
    }
    const url=new URL(route.request().url())
    const folder=url.searchParams.get('folder_path')
    const dataset=url.searchParams.get('dataset_id')
    if(url.pathname==='/api/v1/bills')queries.push(url.search)
    let data:unknown={items:[],total:0}
    if(url.pathname==='/api/v1/bills/folders')data={
      items:[{dataset_id:ds,total:2,folders:[
        {label:'诊疗明细书',path:'诊疗明细书',total:1,children:[
          {label:'第一批',path:'诊疗明细书/第一批',total:1,children:[]}]},
        {label:'诊断书',path:'诊断书',total:1,children:[]}
      ]}]}
    if(url.pathname==='/api/v1/phase10/bill-types')data={items:[]}
    const entries=[
      {id:a,stem:'claim_D1',source_relative_path:'诊疗明细书/第一批/claim.pdf'},
      {id:b,stem:'another_D1',source_relative_path:'诊断书/another.pdf'}
    ]
    const scoped=dataset===ds&&folder?entries.filter(v=>v.source_relative_path.startsWith(folder+'/')):entries
    if(url.pathname==='/api/v1/bills')data={items:scoped.map(item=>({
      ...item,bill_type:'HG02-001',classification_state:'CLASSIFIED',annotation_state:'UNANNOTATED',ready:true,
      has_exception:false,recognition_date:date,version:0,is_mock:true
    })),total:scoped.length}
    if(url.pathname==='/api/v1/bills/summary')data={total:scoped.length,annotated:0,
      unannotated:scoped.length,not_required:0,exceptions:0}
    if(url.pathname.startsWith('/api/v1/bills/')&&url.pathname.endsWith('/annotation'))data={
      id:url.pathname.split('/')[4],stem:url.pathname.split('/')[4]===a?'claim_D1':'another_D1',
      bill_type:'HG02-001',classification_state:'CLASSIFIED',annotation_state:'UNANNOTATED',ready:true,
      recognition_date:date,source_relative_path:'诊疗明细书/第一批/claim.pdf',
      version:0,source:'RESULT_JSON',is_mock:true,images:[],blocked_reason:null,
      fields:[{key:'name:字段',name:'字段',value:'原值',needReview:false,candidates:[]}],tables:[]
    }
    await route.fulfill({json:{data}})
  })
  await page.goto('/annotation')
  await expect(page.locator('.bill-item')).toHaveCount(2)
  const selector=page.locator('.folder-select-area .el-select')
  await selector.click()
  await page.locator('.el-select-dropdown:visible .el-tree-node__expand-icon').first().click()
  await expect(page.getByText('诊疗明细书 (1)',{exact:true})).toBeVisible()
  await page.getByText('诊疗明细书 (1)',{exact:true}).click()
  await expect(page.locator('.bill-item')).toHaveCount(1)
  await expect(page.locator('.bill-item')).toContainText('claim_D1')
  await expect(page.locator('.annotation-navigator')).toContainText('当前范围 1 份')
  expect(queries.some(q=>decodeURIComponent(q).includes('folder_path=诊疗明细书'))).toBe(true)
  const field=page.locator('.field-row textarea')
  await field.fill('修改未保存')
  await selector.click()
  await page.getByText('诊断书 (1)',{exact:true}).click()
  const dialog=page.getByRole('dialog',{name:'当前账票有未保存修改'})
  await expect(dialog).toBeVisible()
  await expect(field).toHaveValue('修改未保存')
  await expect(page.locator('.bill-item')).toContainText('claim_D1')
  await expect(page.locator('.annotation-navigator')).toContainText('已修改字段 1')
  await dialog.getByRole('button',{name:'取消切换'}).click()
  await expect(dialog).toBeHidden()
  await expect(field).toHaveValue('修改未保存')
  await selector.click()
  await page.getByText('诊断书 (1)',{exact:true}).click()
  await expect(dialog).toBeVisible()
  await dialog.getByRole('button',{name:'放弃修改并切换'}).click()
  await expect(page.locator('.bill-item')).toHaveCount(1)
  await expect(page.locator('.bill-item')).toContainText('another_D1')
  await expect(page.locator('.annotation-navigator')).toContainText('当前范围 1 份')
  await expect(page.getByRole('button',{name:'下一份',exact:true})).toBeDisabled()
  expect(writes).toBe(0)
  expect(errors).toEqual([])
})
