
import {test,expect} from '@playwright/test'
const date='2026-12-09'
const id='11111111-1111-4111-8111-111111111111'
test('Phase 11.13.1 actual desktop geometry, collapse, drag and independent scroll',async({page})=>{
 let writes=0
 await page.setViewportSize({width:1600,height:940})
 await page.route('**/api/v1/**',async route=>{
   if(route.request().method()!=='GET'){
     writes++;await route.fulfill({status:405,json:{detail:'read-only test'}});return
   }
   const path=new URL(route.request().url()).pathname
   let data:any={items:[],total:0}
   if(path==='/api/v1/bills')data={items:Array.from({length:10},(_,i)=>({
     id:i===0?id:`${String(i+1).padStart(8,'0')}-1111-4111-8111-111111111111`,
     stem:'claim_D'+(i+1),bill_type:'HG02-001',classification_state:'CLASSIFIED',annotation_state:'ANNOTATED',
     has_exception:false,recognition_date:date,source_relative_path:'claim.pdf'
   })),total:10}
   if(path==='/api/v1/bills/summary')data={total:10,annotated:10,unannotated:0,not_required:0,exceptions:0}
   if(path.startsWith('/api/v1/bills/')&&path.endsWith('/annotation'))
     data={id,stem:'claim_D1',bill_type:'HG02-001',classification_state:'CLASSIFIED',
       annotation_state:'ANNOTATED',ready:true,recognition_date:date,
       source_relative_path:'claim.pdf',version:2,source:'STANDARD_ANSWER',is_mock:true,
       images:[],blocked_reason:null,
       fields:Array.from({length:32},(_,i)=>({key:'field_'+i,name:'字段 '+i,value:'示例值 '+i})),tables:[]}
   await route.fulfill({json:{data}})
 })
 await page.goto('/annotation')
 const l=page.locator('.bill-list-panel'),m=page.locator('.preview-panel'),r=page.locator('.field-panel')
 await expect(l).toBeVisible();await expect(m).toBeVisible();await expect(r).toBeVisible()
 const bounds=async()=>({
  list:await l.boundingBox(),image:await m.boundingBox(),field:await r.boundingBox(),
  workspace:await page.locator('.annotation-layout').boundingBox(),
 })
 const b=await bounds()
 expect(b.list&&b.image&&b.field&&b.workspace).toBeTruthy()
 expect(b.list!.x+b.list!.width).toBeLessThan(b.image!.x+12)
 expect(b.image!.x+b.image!.width).toBeLessThan(b.field!.x+12)
 expect(Math.abs(b.list!.y-b.image!.y)).toBeLessThan(140)
 const ratio=b.list!.width/b.workspace!.width
 expect(ratio).toBeGreaterThan(.15);expect(ratio).toBeLessThan(.26)
 const listMetrics=await page.locator('.bill-list').evaluate(e=>({scroll:e.scrollHeight,view:e.clientHeight}))
 const fieldMetrics=await page.locator('.field-list').evaluate(e=>({scroll:e.scrollHeight,view:e.clientHeight}))
 expect(listMetrics.scroll).toBeGreaterThan(listMetrics.view)
 expect(fieldMetrics.scroll).toBeGreaterThan(fieldMetrics.view)
 const beforeListScroll=await page.locator('.bill-list').evaluate(e=>e.scrollTop)
 await page.locator('.field-list').evaluate(e=>{e.scrollTop=200})
 await expect.poll(()=>page.locator('.field-list').evaluate(e=>e.scrollTop)).toBeGreaterThan(0)
 expect(await page.locator('.bill-list').evaluate(e=>e.scrollTop)).toBe(beforeListScroll)
 const handle=page.getByRole('separator',{name:'调整账票列表宽度'})
 const start=await handle.boundingBox()
 await page.mouse.move(start!.x+start!.width/2,start!.y+start!.height/2)
 await page.mouse.down();await page.mouse.move(start!.x+start!.width/2+85,start!.y+start!.height/2,{steps:8});await page.mouse.up()
 const dragged=await bounds()
 expect(dragged.list!.width).toBeGreaterThan(b.list!.width+25)
 await handle.focus();await page.keyboard.press('ArrowLeft')
 const keyboard=await bounds()
 expect(keyboard.list!.width).toBeLessThan(dragged.list!.width)
 await page.getByRole('button',{name:'隐藏账票条'}).click()
 await expect(l).toHaveCount(0)
 const collapsedImage=await m.boundingBox()
 expect(collapsedImage!.x).toBeLessThan(b.image!.x)
 expect(collapsedImage!.width).toBeGreaterThan(b.image!.width)
 await page.getByRole('button',{name:'显示账票条'}).click()
 await expect(l).toBeVisible()
 expect(writes).toBe(0)
 await page.screenshot({path:'test-results/phase11131-three-column.png',fullPage:false})
})
