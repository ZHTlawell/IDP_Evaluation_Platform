import {test,expect} from '@playwright/test'
const date='2026-12-09',ds='33333333-3333-4333-8333-333333333333',id='11111111-1111-4111-8111-111111111111',answerId='44444444-4444-4444-8444-444444444444'
const answer={id:answerId,name:'诊疗明细书 V1',dataset_name:'测试目录 A',recognition_date:'2026-12-03',folder_path:'第一批',total:1,directory:'answer_sets/'+answerId,skipped:[],manifest_sha256:'a'.repeat(64)}
const dirs={items:[{dataset_id:ds,dataset_name:'测试目录 A',total:1,folders:[{label:'第一批',path:'第一批',total:1,children:[]}]}]}
test('independent evaluation selects source folder and old answer, reviews table rows, guards start',async({page})=>{
 let previewCalls:any[]=[],runCalls:any[]=[],errors:string[]=[]
 page.on('pageerror',e=>errors.push(e.message))
 await page.route('**/api/v1/**',async route=>{
  const url=new URL(route.request().url()),path=url.pathname,method=route.request().method()
  let data:any={items:[],total:0}
  if(path==='/api/v1/bills/folders')data=dirs
  if(path==='/api/v1/answer-sets')data={items:[answer]}
  if(path==='/api/v1/answer-sets/recognition-dates')data={items:[{recognition_date:date,total:1}]}
  if(path==='/api/v1/bills')data={total:1,items:[{id,stem:'claim_D1',bill_type:'HG02-001',annotation_state:'UNANNOTATED',has_exception:false}]}
  if(path==='/api/v1/evaluation/fields')data={bill_types:[]}
  if(path==='/api/v1/answer-sets/preview'&&method==='POST'){
   const payload=route.request().postDataJSON();previewCalls.push(payload)
   const resolved=Boolean(payload.manual_mappings?.[id])
   data={answer_set:answer,candidate_bills:1,matched:resolved?1:0,excluded:resolved?0:1,unmatched_answers:0,unused_answers:[],
    exclusions:resolved?[]:[{bill_id:id,stem:'claim_D1',reason:'ROW_MAPPING_REVIEW_REQUIRED'}],
    row_reviews:resolved?[]:[{bill_id:id,stem:'claim_D1',source_sha256:'b'.repeat(64),answer_sha256:'c'.repeat(64),tables:[{table_key:'table:0:明細',table_name:'明細',actual_rows:[{'金額':'incorrect'}],answer_rows:[{'金額':'100'}],suggested:[-1]}]}]}
  } else if(path==='/api/v1/evaluation/tasks'&&method==='POST'){
   runCalls.push(route.request().postDataJSON())
   await route.fulfill({status:409,json:{detail:'mock only'}});return
  }else if(method!=='GET'){throw new Error('Unexpected write '+path)}
  await route.fulfill({json:{data}})
 })
 await page.goto('/evaluation?recognition_date='+date)
 await page.getByText('独立标准答案目录',{exact:true}).click()
 await page.locator('.independent-config .el-select').first().click()
 await page.getByText('测试目录 A',{exact:true}).click()
 await page.locator('.independent-config .el-select').nth(1).click()
 await page.getByText('诊疗明细书 V1 · 2026-12-03 · 1 份',{exact:true}).click()
 await expect(page.getByRole('button',{name:'开始评测',exact:true})).toBeDisabled()
 await page.getByRole('button',{name:'匹配检查'}).click()
 await expect(page.getByText('ROW_MAPPING_REVIEW_REQUIRED',{exact:true})).toBeVisible()
 await expect(page.getByRole('button',{name:'开始评测',exact:true})).toBeDisabled()
 await page.getByRole('button',{name:'确认表格行'}).click()
 const dialog=page.getByRole('dialog',{name:'确认跨版本表格行对应关系'})
 await expect(dialog).toBeVisible()
 await expect(dialog.getByRole('button',{name:'确认并重新检查'})).toBeDisabled()
 await dialog.locator('.el-select').click()
 await page.getByText('标准答案第 1 行',{exact:true}).click()
 await dialog.getByRole('button',{name:'确认并重新检查'}).click()
 await expect(page.getByRole('button',{name:'开始评测',exact:true})).toBeEnabled()
 expect(previewCalls).toHaveLength(2)
 expect(previewCalls[0].dataset_id).toBe(ds)
 expect(previewCalls[0].answer_set_id).toBe(answerId)
 expect(previewCalls[1].manual_mappings[id].tables['table:0:明細']).toEqual([0])
 await page.getByRole('button',{name:'开始评测',exact:true}).click()
 await expect(page.getByText('确认独立答案评测')).toBeVisible()
 await page.getByRole('button',{name:'取消',exact:true}).last().click()
 expect(runCalls).toHaveLength(0)
 expect(errors).toEqual([])
})
test('annotation creates a named answer snapshot from an explicit source directory and date',async({page})=>{
 const creates:any[]=[]
 await page.route('**/api/v1/**',async route=>{
  const path=new URL(route.request().url()).pathname
  let data:any={items:[],total:0}
  if(path==='/api/v1/bills/folders')data=dirs
  if(path==='/api/v1/bills/summary')data={total:0,annotated:0,unannotated:0,not_required:0,exceptions:0}
  if(path==='/api/v1/answer-sets'&&route.request().method()==='POST'){
   creates.push(route.request().postDataJSON())
   data=answer
  }else if(route.request().method()!=='GET'){throw new Error('Unexpected write '+path)}
  await route.fulfill({json:{data}})
 })
 await page.goto('/annotation?recognition_date=2026-12-03&dataset_id='+ds)
 await page.getByRole('button',{name:'创建标准答案集'}).click()
 const dialog=page.getByRole('dialog',{name:'创建独立标准答案集'})
 await dialog.getByPlaceholder('例如：诊疗明细书标准答案 V1').fill('诊疗明细书 V1')
 await dialog.getByRole('button',{name:'创建答案集'}).click()
 await expect(dialog).toBeHidden()
 expect(creates).toHaveLength(1)
 expect(creates[0]).toEqual({name:'诊疗明细书 V1',dataset_id:ds,folder_path:'',recognition_date:'2026-12-03'})
})
