import {test,expect} from '@playwright/test'
test('focus mode fills viewport, preserves edits and toggles bill sidebar', async ({page})=>{
  await page.setViewportSize({width:1500,height:900})
  const ids=['11111111-1111-4111-8111-111111111111','22222222-2222-4222-8222-222222222222']
  const image='data:image/svg+xml,'+encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" width="900" height="1200"><rect width="900" height="1200" fill="white"/><text x="20" y="55">Synthetic bill</text></svg>')
  let writes=0
  await page.route('**/api/v1/**',async route=>{
    if(route.request().method()!=='GET'){writes++;return route.fulfill({status:405,json:{detail:'read-only test'}})}
    const path=new URL(route.request().url()).pathname
    const bills=ids.map((id,i)=>({id,stem:'claim_D'+(i+1),bill_type:'HG02-001',classification_state:'CLASSIFIED',annotation_state:'ANNOTATED',ready:true,version:1,recognition_date:'2026-12-15',source_relative_path:'claim.pdf'}))
    let data:any={items:[],total:0}
    if(path==='/api/v1/bills')data={items:bills,total:2}
    if(path==='/api/v1/bills/summary')data={total:2,annotated:2,unannotated:0,not_required:0,exceptions:0}
    if(path.endsWith('/annotation'))data={...bills.find(b=>path.includes(b.id)),source:'STANDARD_ANSWER',images:[{id:'img',name:'claim.png',url:image,size:100}],fields:Array.from({length:60},(_,i)=>({key:'field'+i,name:'Field '+i,value:'original',needReview:false,candidates:[]})),tables:[]}
    return route.fulfill({json:{data}})
  })
  await page.goto('/annotation')
  const layout=page.locator('.annotation-layout'), list=page.locator('.bill-list-panel'), preview=page.locator('.preview-panel'), fields=page.locator('.field-panel')
  await expect(preview.locator('img')).toBeVisible()
  const field=fields.locator('textarea').first()
  await field.fill('unsaved edit')
  await page.getByRole('button',{name:'专注标注',exact:true}).click()
  await expect(layout).toHaveClass(/focus-mode/)
  for(const selector of ['.app-sidebar','.app-topbar','.app-footer','.page-heading','.annotation-filters','.annotation-summary']){
    await expect(page.locator(selector)).toBeHidden()
  }
  await expect(list).toBeVisible()
  await expect(field).toHaveValue('unsaved edit')
  await expect(page.getByRole('button',{name:'保存修改',exact:true})).toBeInViewport()
  const b=(await layout.boundingBox())!
  expect(b.x).toBeLessThan(10)
  expect(b.y).toBeLessThan(65)
  expect(b.width).toBeGreaterThan(1480)
  expect(b.y+b.height).toBeLessThanOrEqual(900)
  expect(b.height).toBeGreaterThan(830)
  const before=(await preview.boundingBox())!
  await page.getByRole('button',{name:'隐藏账票条'}).click()
  await expect(list).toHaveCount(0)
  expect((await preview.boundingBox())!.width).toBeGreaterThan(before.width)
  await page.getByRole('button',{name:'显示账票条'}).click()
  await expect(list).toBeVisible()
  await list.locator('.bill-item').nth(1).click()
  await expect(page.getByRole('dialog',{name:'当前账票有未保存修改'})).toBeVisible()
  await page.getByRole('button',{name:'取消切换'}).click()
  await expect(field).toHaveValue('unsaved edit')
  await page.getByRole('button',{name:'退出专注标注'}).click()
  await expect(page.locator('.app-sidebar')).toBeVisible()
  await expect(page.locator('.app-topbar')).toBeVisible()
  await expect(page.locator('.annotation-filters')).toBeVisible()
  await expect(field).toHaveValue('unsaved edit')
  expect(writes).toBe(0)
})
