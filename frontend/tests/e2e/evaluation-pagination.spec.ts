import { test, expect } from '@playwright/test'

test('scoped evaluation loads over 200 bills across pages and sends complete IDs', async ({page}) => {
  const dataset='11111111-1111-4111-8111-111111111111'
  const date='2026-12-03'
  const ids=Array.from({length:211},(_,i)=>`00000000-0000-4000-8000-${String(i+1).padStart(12,'0')}`)
  const pages:number[]=[]
  await page.route('**/api/v1/bills?*', r=>{
    const params=new URL(r.request().url()).searchParams
    expect(params.get('dataset_id')).toBe(dataset)
    const pageNumber=Number(params.get('page'))
    pages.push(pageNumber)
    const start=(pageNumber-1)*200
    return r.fulfill({json:{data:{items:ids.slice(start,start+200).map(id=>({id,stem:id,bill_type:'HG02-001',annotation_state:'ANNOTATED',has_exception:false})),total:211}}})
  })
  await page.route('**/api/v1/evaluation/fields?*', r=>r.fulfill({json:{data:{bill_types:[]}}}))
  await page.route('**/api/v1/evaluation/configs', r=>r.fulfill({json:{data:{items:[]}}}))
  let submitted: Record<string,unknown>|null=null
  await page.route('**/api/v1/evaluation/tasks', async r=>{
    submitted=r.request().postDataJSON()
    await r.fulfill({status:422,json:{detail:'synthetic validation stub'}})
  })
  await page.goto('/evaluation?dataset_id='+dataset+'&recognition_date='+date)
  await expect(page.getByText('当前日期已加载 211 / 211 张')).toBeVisible()
  expect(pages).toEqual([1,2])
  await expect(page.getByRole('button',{name:'开始评测'})).toBeEnabled()
  await page.getByRole('button',{name:'开始评测'}).click()
  await page.getByRole('button',{name:'开始评测',exact:true}).last().click()
  await expect.poll(()=>submitted).not.toBeNull()
  expect(submitted?.dataset_id).toBe(dataset)
  expect(submitted?.bill_ids).toEqual(ids)
})

test('scoped evaluation refuses inconsistent page totals', async ({page})=>{
  const dataset='11111111-1111-4111-8111-111111111111'
  await page.route('**/api/v1/bills?*',r=>{
    const n=Number(new URL(r.request().url()).searchParams.get('page'))
    const items=n===1?Array.from({length:200},(_,i)=>({id:String(i),stem:String(i),bill_type:'HG02-001',annotation_state:'ANNOTATED',has_exception:false})):Array.from({length:10},(_,i)=>({id:String(i+200),stem:'x',bill_type:'HG02-001',annotation_state:'ANNOTATED',has_exception:false}))
    return r.fulfill({json:{data:{items,total:n===1?211:210}}})
  })
  await page.goto('/evaluation?dataset_id='+dataset+'&recognition_date=2026-12-03')
  await expect(page.getByText('账票列表扫描期间发生变化，请刷新后重试')).toBeVisible()
  await expect(page.getByRole('button',{name:'开始评测'})).toBeDisabled()
})
