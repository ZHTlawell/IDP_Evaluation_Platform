import {test,expect} from '@playwright/test'
const date='2026-12-09'
const id1='11111111-1111-4111-8111-111111111111',id2='22222222-2222-4222-8222-222222222222'
async function setup(page:any){
 let writes=0
 await page.route('**/api/v1/**',async(route:any)=>{
  const url=new URL(route.request().url()),path=url.pathname
  if(route.request().method()!=='GET'){writes++;await route.fulfill({status:405,json:{detail:'no writes'}});return}
  let data:any={items:[],total:0}
  if(path==='/api/v1/bills')data={items:[
   {id:id1,stem:'claim_D1',bill_type:'HG02-001',annotation_state:'UNANNOTATED',classification_state:'CLASSIFIED',has_exception:false,recognition_date:date,source_relative_path:'claim.pdf',ready:true},
   {id:id2,stem:'claim_D2',bill_type:'HG02-001',annotation_state:'ANNOTATED',classification_state:'CLASSIFIED',has_exception:false,recognition_date:date,source_relative_path:'claim2.pdf',ready:true}
  ],total:2}
  else if(path==='/api/v1/bills/summary')data={total:2,annotated:1,unannotated:1,not_required:0,exceptions:0}
  else if(path.startsWith('/api/v1/bills/') && path.endsWith('/annotation')) {
   const selected=path.includes(id1)?id1:id2
   data={id:selected,stem:selected===id1?'claim_D1':'claim_D2',bill_type:'HG02-001',
   classification_state:'CLASSIFIED',annotation_state:'UNANNOTATED',ready:true,has_exception:false,
   recognition_date:date,source_relative_path:'claim.pdf',version:1,is_mock:false,source:'RESULT',
   images:[],blocked_reason:null,
   fields:[{key:'name',name:'氏名',value:'山田太郎'},{key:'hospital',name:'医療機関名',value:'東京病院'},{key:'blank',name:'住所',value:''}],
   tables:[{table_key:'table:0',tableName:'明細書',columns:['金額'],rows:[{row_id:'row1',row_kind:'ORIGINAL',cells:{'金額':'100'}}],deleted_rows:[],editable:true,blocked_reason:null}]}
  }else if(path==='/api/v1/evaluation/fields')data={bill_types:[]}
  else if(path==='/api/v1/evaluation/configs')data={items:[]}
  await route.fulfill({json:{data}})
 })
 return ()=>writes
}
test('Phase 11.13 annotation filters, comparison, navigation and dirty guard',async({page})=>{
 const writes=await setup(page)
 await page.goto('/annotation')
 await expect(page.getByText('连续标注')).toBeVisible()
 await expect(page.locator('.field-row')).toHaveCount(3)
 await page.getByPlaceholder('搜索字段名称或字段键').fill('医療')
 await expect(page.locator('.field-row')).toHaveCount(1)
 await page.getByPlaceholder('搜索字段名称或字段键').clear()
 await page.locator('.field-toolbar .el-radio-button').filter({hasText:'空值'}).click()
 await expect(page.locator('.field-row')).toHaveCount(1)
 await page.locator('.field-toolbar .el-radio-button').filter({hasText:'全部'}).click()
 await page.getByText('显示原值对照').click()
 await expect(page.getByText('载入时原值：山田太郎')).toBeVisible()
 const name=page.locator('.field-row').filter({hasText:'氏名'}).locator('textarea')
 await name.fill('修改测试')
 await expect(page.getByText('已修改字段 1')).toBeVisible()
 await page.locator('.field-toolbar .el-radio-button').filter({hasText:'已修改'}).click()
 await expect(page.locator('.field-row')).toHaveCount(1)
 await page.getByRole('button',{name:'下一份',exact:true}).first().click()
 await expect(page.getByRole('dialog',{name:'当前账票有未保存修改'})).toBeVisible()
 await page.getByRole('button',{name:'取消切换'}).click()
 expect(writes()).toBe(0)
})
test('Phase 11.14 preflight is read-only and scoped run requires confirmation',async({page})=>{
 const writes=await setup(page)
 await page.goto('/evaluation?recognition_date='+date)
 await expect(page.getByText('可参与（预估）')).toBeVisible()
 await expect(page.getByText('待检查（预估）')).toBeVisible()
 await expect(page.getByRole('button',{name:'展开高级字段配置'})).toBeVisible()
 await page.getByRole('button',{name:'展开高级字段配置'}).click()
 await expect(page.getByRole('button',{name:'收起高级字段配置'})).toBeVisible()
 await page.getByRole('button',{name:'开始评测',exact:true}).click()
 await expect(page.getByText(/本次将对 2 张候选账票执行本地评测/)).toBeVisible()
 await page.getByRole('button',{name:'取消'}).last().click()
 expect(writes()).toBe(0)
})


test('Phase 11.14 result tabs and field filters do not alter evaluation results',async({page})=>{
 const id='eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee'
 const run={run_id:id,status:'SUCCEEDED',recognition_date:date,report_relative_path:'reports/'+id+'.html',summary:{
 candidate_bills:2,evaluated_bills:2,excluded_bills:0,fully_correct_bills:1,bill_exact_accuracy:0.5,
 metrics:{counts:{C:3,W:1,M:0,E:0,Z:0},valid_accuracy:0.75,all_accuracy:0.75,valid_total:4,all_total:4,miss_rate:0,extra_rate:0},
 row_metrics:{matched_rows:1,added_rows:0,deleted_rows:0,cancelled_rows:0,source_rows:1,answer_rows:1,row_detection_rate:1,missing_row_rate:0,extra_row_rate:0,row_exact_accuracy:1},
 ordinary_field_metrics:[
 {bill_type:'HG02-001',field_key:'id:name',name:'氏名',counts:{C:1,W:1,M:0,E:0,Z:0},valid_accuracy:0.5},
 {bill_type:'HG02-001',field_key:'id:hospital',name:'医療機関名',counts:{C:2,W:0,M:0,E:0,Z:0},valid_accuracy:1}],
 table_column_metrics:[{bill_type:'HG02-001',table:'明細書',column:'金額',counts:{C:1,W:0,M:0,E:0,Z:0},valid_accuracy:1}],
 system_review_metrics:{counts:{TP:1,FP:0,FN:0,TN:1},valid_samples:2,candidate_samples:2,true_flag_count:1,false_flag_count:1,
 missing_flag_count:0,null_flag_count:0,invalid_flag_count:0,coverage:1,system_intervention_rate:0.5,miss_rate:0,false_positive_rate:0,error_detection_rate:1,alert_precision:1,flag_source:'needReview',semantic_status:'CONFIRMED'},
 system_review_marker_distribution:{overall:{candidate_count:2,true_count:1,false_count:1,missing_count:0,null_count:0,invalid_count:0,valid_count:2,coverage:1},
 ordinary_fields:{candidate_count:2,true_count:1,false_count:1,missing_count:0,null_count:0,invalid_count:0,valid_count:2,coverage:1},
 table_cells:{candidate_count:0,true_count:0,false_count:0,missing_count:0,null_count:0,invalid_count:0,valid_count:0,coverage:null}},
 system_review_coverage_threshold:0.95,system_review_coverage_warnings:[],
 system_review_field_rankings:[],system_review_bill_type_metrics:[],system_review_field_metrics:[],system_review_column_metrics:[],
 exclusion_reasons:{}
 }}
 let writes=0
 await page.route('**/api/v1/**',async route=>{
  const url=new URL(route.request().url())
  if(route.request().method()==='POST'&&url.pathname==='/api/v1/evaluation/tasks'){
   writes++;await route.fulfill({status:201,json:{data:run}});return
  }
  if(route.request().method()!=='GET'){
   throw new Error('Unexpected write request '+url.pathname)
  }
  let data:any={items:[],total:0}
  if(url.pathname==='/api/v1/bills')data={items:[
   {id:id1,stem:'claim_D1',bill_type:'HG02-001',annotation_state:'ANNOTATED',has_exception:false},
   {id:id2,stem:'claim_D2',bill_type:'HG02-001',annotation_state:'ANNOTATED',has_exception:false}],total:2}
  if(url.pathname==='/api/v1/evaluation/fields')data={bill_types:[]}
  await route.fulfill({json:{data}})
 })
 await page.goto('/evaluation?recognition_date='+date)
 await page.getByRole('button',{name:'开始评测',exact:true}).click()
 await page.getByRole('button',{name:'开始评测',exact:true}).last().click()
 await expect(page.getByRole('heading',{name:'本次评测结果'})).toBeVisible()
 await expect(page.getByText('75.00%',{exact:true}).first()).toBeVisible()
 await page.getByRole('tab',{name:'普通字段'}).click()
 await expect(page.getByText('氏名',{exact:true})).toBeVisible()
 await page.getByText('仅看低于85%的字段').click()
 await expect(page.getByText('氏名',{exact:true})).toBeVisible()
 await expect(page.getByText('医療機関名',{exact:true})).toHaveCount(0)
 await page.getByRole('tab',{name:'表格字段'}).click()
 await expect(page.getByText('金額',{exact:true})).toHaveCount(0)
 await page.getByText('仅看低于85%的字段').click()
 await expect(page.getByText('金額',{exact:true})).toBeVisible()
 await page.getByRole('tab',{name:'行级与排除'}).click()
 await expect(page.getByRole('heading',{name:'行级统计'})).toBeVisible()
 await page.getByRole('tab',{name:'系统介入与漏检'}).click()
 await expect(page.getByRole('heading',{name:'系统介入与漏检统计'})).toBeVisible()
 await page.getByRole('tab',{name:'评测概览'}).click()
 await expect(page.getByText('75.00%',{exact:true}).first()).toBeVisible()
 expect(writes).toBe(1)
})
