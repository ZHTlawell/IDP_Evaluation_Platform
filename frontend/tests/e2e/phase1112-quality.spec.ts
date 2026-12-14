import {expect,test,Page} from '@playwright/test'

const id='11111111-1111-4111-8111-111111111111'
const billId='33333333-3333-4333-8333-333333333333'
const run1='11111111-1111-4111-8111-aaaaaaaaaaaa'
const run2='22222222-2222-4222-8222-bbbbbbbbbbbb'
const reports=[
 {run_id:run1,recognition_date:'2026-12-09',rule_version:'3.6',created_at:'2026-12-09T09:00:00Z'},
 {run_id:run2,recognition_date:'2026-12-09',rule_version:'3.6',created_at:'2026-12-09T10:00:00Z'}
]
const issue={
 id,category:'RECOGNITION_QUALITY',issue_code:'LOW_ACCURACY',
 title:'医療機関名识别精度偏低',dimension_type:'ORDINARY_FIELD',
 bill_type:'HG02-001',field_name:'医療機関名',column_name:null,
 severity:'HIGH',status:'OPEN',description:'字段识别精度低于阈值',
 current_value:0.75,baseline_value:0.92,delta:-0.17,occurrence_count:2,
 status_note:'',latest_run_id:run2,last_seen_at:'2026-12-09T12:00:00Z',
 evidence:{metric:'valid_accuracy',sample_count:20},
 root_cause:'UNCLASSIFIED',root_cause_note:''
}
const link={
 id:'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb',run_id:run2,snapshot_bill_id:billId,
 bill_type:'HG02-001',stem:'claim_D1',source_relative_path:'source/claim.pdf',
 recognition_date:'2026-12-09',answer_version:2,result_json_sha256:'a',
 answer_json_sha256:'b',metric_key:'valid_accuracy',error_count:1,evidence:{}
}
const fixes=[
 {id:'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',fix_type:'MODEL_VERSION',description:'模型修复 A',
  version_reference:'model2',baseline_run_id:run1,verification_run_id:null,
  verification_status:'PENDING',metric_key:'valid_accuracy',
  before_value:0.75,after_value:null,delta:null,comparison:{}},
 {id:'cccccccc-cccc-4ccc-8ccc-cccccccccccc',fix_type:'PROMPT_VERSION',description:'提示词修复 B',
  version_reference:'prompt2',baseline_run_id:run2,verification_run_id:null,
  verification_status:'PENDING',metric_key:'valid_accuracy',
  before_value:0.75,after_value:null,delta:null,comparison:{}}
]
const detail={
 ...issue,observations:[{run_id:run2,recognition_date:'2026-12-09',
  created_at:'2026-12-09T10:00:00Z',observed_value:0.75,baseline_value:0.92,
  delta:-0.17,evidence:{metric:'valid_accuracy'}}],
 bill_links:[link],fixes,events:[{id:'e',event_type:'ISSUE_CREATED',
 actor:'system',note:'发现异常',payload:{},created_at:'2026-12-09T10:00:00Z'}]
}
async function mock(page:Page, mismatch=false){
 let writes=0
 await page.route('**/api/v1/**',async route=>{
  const method=route.request().method()
  const url=new URL(route.request().url())
  const path=url.pathname
  if(method!=='GET'){
   writes++
   await route.fulfill({status:403,json:{detail:'mock writes disabled'}})
   return
  }
  let data:unknown={items:[],total:0}
  if(path==='/api/v1/reports') data={items:reports,total:2}
  else if(path==='/api/v1/quality/overview')
   data={total:1,open:1,confirmed:0,in_progress:0,resolved:0,ignored:0,by_category:{},by_severity:{}}
  else if(path==='/api/v1/quality/trend') data={points:[{recognition_date:'2026-12-09',
   category:'RECOGNITION_QUALITY',observations:2,unique_issues:1,high:1,medium:0,low:0}]}
  else if(path==='/api/v1/quality/issues') data={items:[issue],total:1}
  else if(path==='/api/v1/quality/issues/'+id) data=detail
  else if(path==='/api/v1/bills/'+billId+'/annotation') data={
   id:billId,stem:mismatch?'a-different-file':link.stem,
   recognition_date:link.recognition_date,source_relative_path:link.source_relative_path,
   version:2,images:[],fields:[],tables:[],bill_type:'HG02-001',classification_state:'CLASSIFIED',
   annotation_state:'ANNOTATED',ready:true,source:'LOCAL',blocked_reason:null,is_mock:false
  }
  else if(path==='/api/v1/bills/summary') data={total:0,annotated:0,unannotated:0,not_required:0,exceptions:0}
  else if(path==='/api/v1/health') data={status:'ok'}
  await route.fulfill({status:200,json:{data}})
 })
 return ()=>writes
}

test('quality details organize fixes, evidence, and isolate each verification selection',async({page})=>{
 const writes=await mock(page)
 await page.goto('/quality')
 await expect(page.getByRole('heading',{name:'质量分析',exact:true})).toBeVisible()
 await expect(page.getByRole('tab',{name:'问题清单'})).toBeVisible()
 await expect(page.getByRole('tab',{name:'问题趋势'})).toBeVisible()
 await page.getByRole('row').filter({hasText:issue.title}).click()
 const drawer=page.getByRole('dialog',{name:'质量问题详情'})
 await expect(drawer).toBeVisible()
 for(const label of ['问题概况','受影响账票','修复验证','历史记录'])
  await expect(drawer.getByRole('tab',{name:label})).toBeVisible()
 await drawer.getByRole('tab',{name:'修复验证'}).click()
 const cards=drawer.locator('.fix-card')
 await expect(cards).toHaveCount(2)
 await expect(drawer.getByRole('button',{name:'登记修复记录'})).toBeVisible()
 await expect(drawer.getByPlaceholder('修复说明')).toHaveCount(0)
 await drawer.getByRole('button',{name:'登记修复记录'}).click()
 await expect(drawer.getByPlaceholder('描述修改了什么，以及预期改善哪个指标')).toBeVisible()
 const first=cards.first()
 const second=cards.nth(1)
 await first.locator('.el-select').click()
 await page.getByRole('option',{name:/22222222/}).click()
 await expect(first.getByRole('button',{name:'验证修复效果'})).toBeEnabled()
 await expect(second.getByRole('button',{name:'验证修复效果'})).toBeDisabled()
 await first.getByRole('button',{name:'验证修复效果'}).click()
 await expect(page.getByText('修复效果验证将写入历史结果')).toBeVisible()
 await page.getByRole('button',{name:'取消'}).last().click()
 expect(writes()).toBe(0)
 await drawer.getByRole('tab',{name:'历史记录'}).click()
 await expect(drawer.getByText('操作审计')).toBeVisible()
 await drawer.getByRole('button',{name:'查看原始证据 JSON'}).click()
 await expect(drawer.locator('pre.evidence')).toContainText('valid_accuracy')
 await drawer.getByRole('button',{name:'Close this dialog'}).click()
 await page.getByRole('tab',{name:'问题趋势'}).click()
 await expect(page.getByText('问题发生趋势')).toBeVisible()
 expect(writes()).toBe(0)
})

test('historical bill link rejects mismatched current identity without writing',async({page})=>{
 const writes=await mock(page,true)
 await page.goto('/quality')
 await page.getByRole('row').filter({hasText:issue.title}).click()
 const drawer=page.getByRole('dialog',{name:'质量问题详情'})
 await drawer.getByRole('tab',{name:'受影响账票'}).click()
 await drawer.getByRole('button',{name:'查看账票'}).click()
 await expect(page).toHaveURL(/\/quality$/)
 await expect(page.getByText('当前账票与历史评测快照不一致')).toBeVisible()
 expect(writes()).toBe(0)
})

test('server query parameters include search, severity and status',async({page})=>{
 const searches:string[]=[]
 await page.route('**/api/v1/quality/issues?*',async route=>{
  searches.push(route.request().url())
  await route.fulfill({json:{data:{items:[],total:0}}})
 })
 await page.goto('/quality')
 await page.getByPlaceholder('搜索全部问题、账票或字段').fill('医療機関')
 await page.getByRole('button',{name:'查询'}).click()
 await expect.poll(()=>searches.some(x=>x.includes('q='))).toBeTruthy()
 await page.locator('.filters .el-select').nth(2).click()
 await page.getByRole('option',{name:'高',exact:true}).click()
 await expect.poll(()=>searches.some(x=>x.includes('severity=HIGH') && x.includes('q='))).toBeTruthy()
})

test('matching historical bill identity can navigate to annotation safely',async({page})=>{
 const writes=await mock(page,false)
 await page.goto('/quality')
 await page.getByRole('row').filter({hasText:issue.title}).click()
 const drawer=page.getByRole('dialog',{name:'质量问题详情'})
 await drawer.getByRole('tab',{name:'受影响账票'}).click()
 await drawer.getByRole('button',{name:'查看账票'}).click()
 await expect(page).toHaveURL(new RegExp('/annotation\\?'))
 await expect(page).toHaveURL(new RegExp('bill='+billId))
 expect(writes()).toBe(0)
})

test('report picker can load beyond the first 200 results without modifying records',async({page})=>{
 const writes=await mock(page)
 const moreReports=Array.from({length:200},(_,i)=>({
  run_id:'e'+String(i).padStart(7,'0')+'-1111-4111-8111-aaaaaaaaaaaa',
  recognition_date:'2026-12-09',rule_version:'3.6',created_at:'2026-12-09T10:00:00Z'
 }))
 await page.route('**/api/v1/reports?*',async route=>{
  const pageNo=new URL(route.request().url()).searchParams.get('page')
  await route.fulfill({json:{data:{items:pageNo==='1'?moreReports:[reports[0]],total:201}}})
 })
 await page.goto('/quality')
 await expect(page.getByRole('button',{name:'加载更多报告'})).toBeVisible()
 await page.getByRole('button',{name:'加载更多报告'}).click()
 await expect(page.getByRole('button',{name:'加载更多报告'})).toHaveCount(0)
 expect(writes()).toBe(0)
})
