import {test,expect} from '@playwright/test'
const id='11111111-1111-4111-8111-111111111111'
const png='data:image/svg+xml,'+encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" width="900" height="1200"><rect width="900" height="1200" fill="white"/><text x="20" y="55" font-size="40">TOP LEFT</text><text x="690" y="1180" font-size="40">BOTTOM</text></svg>')
test('wheel zoom, drag into edges, reset, rotate and switch image',async({page})=>{
 await page.setViewportSize({width:1500,height:900})
 const errors:string[]=[]
 let writes=0
 page.on('pageerror',e=>errors.push(e.message))
 await page.route('**/api/v1/**',async route=>{
  if(route.request().method()!=='GET'){writes++;await route.fulfill({status:405,json:{detail:'no writes'}});return}
  const url=new URL(route.request().url()),path=url.pathname
  let data:any={items:[],total:0}
  if(path==='/api/v1/bills')data={items:[{id,stem:'claim_D1',bill_type:'HG02-001',classification_state:'CLASSIFIED',annotation_state:'UNANNOTATED',has_exception:false}],total:1}
  if(path==='/api/v1/bills/summary')data={total:1,annotated:0,unannotated:1,not_required:0,exceptions:0}
  if(path.endsWith('/annotation'))data={id,stem:'claim_D1',source:'RECOGNITION_RESULT',bill_type:'HG02-001',classification_state:'CLASSIFIED',annotation_state:'UNANNOTATED',ready:true,version:0,images:[{id:'a',name:'first.png',url:png,size:100},{id:'b',name:'second.png',url:png,size:100}],fields:[],tables:[]}
  await route.fulfill({json:{data}})
 })
 await page.goto('/annotation')
 const pane=page.getByLabel('图片预览区域')
 await expect(pane).toBeVisible()
 const button=page.getByRole('button',{name:'适应'})
 const before=await pane.evaluate((e:HTMLElement)=>({sw:e.scrollWidth,cw:e.clientWidth,sh:e.scrollHeight,ch:e.clientHeight}))
 expect(before.sw).toBeLessThanOrEqual(before.cw+2)
 await pane.scrollIntoViewIfNeeded()
 const box=await pane.boundingBox()
 await page.mouse.move(box!.x+box!.width*.75,box!.y+box!.height*.75)
 await page.mouse.wheel(0,-600)
 await expect(page.locator('.preview-actions > span')).toHaveText('105%')
 for(let i=0;i<20;i++)await page.mouse.wheel(0,-120)
 await expect(page.locator('.preview-actions > span')).toHaveText('205%')
 const zoomed=await pane.evaluate((e:HTMLElement)=>({sw:e.scrollWidth,cw:e.clientWidth,sh:e.scrollHeight,ch:e.clientHeight,top:e.scrollTop,left:e.scrollLeft}))
 expect(zoomed.sw).toBeGreaterThan(zoomed.cw)
 expect(zoomed.sh).toBeGreaterThan(zoomed.ch)
 await page.mouse.move(box!.x+box!.width*.5,box!.y+box!.height*.5)
 await page.mouse.down()
 await page.mouse.move(box!.x+box!.width*.2,box!.y+box!.height*.2,{steps:8})
 await page.mouse.up()
 const dragged=await pane.evaluate((e:HTMLElement)=>({top:e.scrollTop,left:e.scrollLeft}))
 expect(dragged.top).toBeGreaterThan(zoomed.top)
 expect(dragged.left).toBeGreaterThan(zoomed.left)
 await button.click()
 await expect(page.locator('.preview-actions > span')).toHaveText('100%')
 const reset=await pane.evaluate((e:HTMLElement)=>({sw:e.scrollWidth,cw:e.clientWidth}))
 expect(reset.sw).toBeLessThanOrEqual(reset.cw+2)
 await page.getByRole('button',{name:'旋转'}).click()
 await expect(pane).toBeVisible()
 await page.getByRole('button',{name:/2 · second.png/}).click()
 await expect(page.locator('.preview-actions > span')).toHaveText('100%')
 expect(errors).toEqual([])
 expect(writes).toBe(0)
})

test('PDF multiple pages support wheel zoom, panning and page-switch reset',async({page})=>{
 const {readFileSync}=await import('node:fs')
 const pdf=readFileSync('tests/fixtures/panzoom-2pages.pdf')
 const errors:string[]=[]
 page.on('pageerror',error=>errors.push(error.message))
 await page.route('**/mock-pdf.pdf',route=>route.fulfill({status:200,contentType:'application/pdf',body:pdf}))
 await page.route('**/api/v1/**',route=>{
  const path=new URL(route.request().url()).pathname
  let data:any={items:[],total:0}
  if(path==='/api/v1/bills')data={items:[{id,stem:'bill.pdf',bill_type:'HG02-001',classification_state:'CLASSIFIED',annotation_state:'UNANNOTATED',has_exception:false}],total:1}
  if(path==='/api/v1/bills/summary')data={total:1,annotated:0,unannotated:1,not_required:0,exceptions:0}
  if(path.endsWith('/annotation'))data={id,stem:'bill.pdf',source:'RECOGNITION_RESULT',bill_type:'HG02-001',classification_state:'CLASSIFIED',annotation_state:'UNANNOTATED',ready:true,version:0,images:[{id:'pdf1',name:'mock.pdf',url:'/mock-pdf.pdf',size:844}],fields:[],tables:[]}
  return route.fulfill({json:{data}})
 })
 await page.goto('/annotation')
 const pane=page.getByLabel('PDF 页面预览区域')
 await expect(pane.locator('img')).toBeVisible({timeout:15000})
 await expect.poll(()=>pane.locator('img').evaluate((e:HTMLImageElement)=>e.naturalWidth)).toBeGreaterThan(0)
 await pane.scrollIntoViewIfNeeded()
 const box=await pane.boundingBox()
 await page.mouse.move(box!.x+box!.width*.5,box!.y+box!.height*.5)
 await page.mouse.wheel(0,-650)
 await expect(page.locator('.preview-actions > span')).toHaveText('105%')
 for(let i=0;i<20;i++)await page.mouse.wheel(0,-120)
 await expect(page.locator('.preview-actions > span')).toHaveText('205%')
 await expect.poll(()=>pane.evaluate((e:HTMLElement)=>e.scrollWidth-e.clientWidth)).toBeGreaterThan(0)
 await page.locator('.pdf-pages button').nth(1).click()
 await expect(page.locator('.pdf-pages button.selected')).toContainText('2')
 await expect(page.locator('.preview-actions > span')).toHaveText('100%')
 await expect.poll(()=>pane.locator('img').evaluate((e:HTMLImageElement)=>e.naturalWidth)).toBeGreaterThan(0)
 expect(errors).toEqual([])
})
