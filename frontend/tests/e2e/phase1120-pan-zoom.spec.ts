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
 const image=pane.locator('.pan-zoom-rotated')
 const before=await image.boundingBox()
 expect(before!.width).toBeGreaterThan(0)
 await pane.scrollIntoViewIfNeeded()
 const box=await pane.boundingBox()
 const fixedPane=box
 await page.mouse.move(box!.x+box!.width*.5,box!.y+box!.height*.5)
 await page.mouse.wheel(0,-600)
 await expect(page.locator('.preview-actions > span')).toHaveText('107%')
 for(let i=0;i<20;i++)await page.mouse.wheel(0,-120)
 await expect(page.locator('.preview-actions > span')).toHaveText('247%')
 const zoomed=(await image.boundingBox())!
 expect(zoomed.width).toBeGreaterThan(box!.width)
 expect(zoomed.height).toBeGreaterThan(box!.height)
 expect(await pane.boundingBox()).toEqual(fixedPane)
 // After wheel idle, use real target dimensions instead of a scaled low-res layer.
 await expect(image).toHaveCSS('will-change','auto')
 const settled=await image.evaluate((el:HTMLElement)=>{
   const rect=el.getBoundingClientRect(), style=getComputedStyle(el)
   return {x:rect.x,y:rect.y,width:rect.width,height:rect.height,
     layoutWidth:parseFloat(style.width),layoutHeight:parseFloat(style.height),
     scale:new DOMMatrixReadOnly(style.transform).a}
 })
 expect(Math.abs(settled.width-settled.layoutWidth)).toBeLessThan(1)
 expect(Math.abs(settled.height-settled.layoutHeight)).toBeLessThan(1)
 expect(settled.scale).toBeCloseTo(1,5)
 expect(Math.abs(settled.x-zoomed.x)).toBeLessThan(1)
 expect(Math.abs(settled.y-zoomed.y)).toBeLessThan(1)
 expect(Math.abs(settled.width-zoomed.width)).toBeLessThan(1)
 await page.mouse.move(box!.x+box!.width*.5,box!.y+box!.height*.5)
 await page.mouse.down()
 await page.mouse.move(box!.x+box!.width*.2,box!.y+box!.height*.2,{steps:8})
 await page.mouse.up()
 await expect.poll(async()=>(await image.boundingBox())!.x).toBeLessThan(zoomed.x)
 const dragged=(await image.boundingBox())!
 expect(dragged.y).toBeLessThan(zoomed.y)
 // Drag to both extreme corners: all document edges remain reachable.
 await page.mouse.move(box!.x+box!.width*.5,box!.y+box!.height*.5)
 await page.mouse.down()
 await page.mouse.move(box!.x-2000,box!.y-2000)
 await page.mouse.up()
 await expect.poll(async()=>Math.abs((await image.boundingBox())!.x+(await image.boundingBox())!.width-box!.x-box!.width)).toBeLessThan(2)
 await expect.poll(async()=>Math.abs((await image.boundingBox())!.y+(await image.boundingBox())!.height-box!.y-box!.height)).toBeLessThan(2)
 await page.mouse.move(box!.x+box!.width*.5,box!.y+box!.height*.5)
 await page.mouse.down()
 await page.mouse.move(box!.x+3000,box!.y+3000)
 await page.mouse.up()
 await expect.poll(async()=>Math.abs((await image.boundingBox())!.x-box!.x)).toBeLessThan(2)
 await expect.poll(async()=>Math.abs((await image.boundingBox())!.y-box!.y)).toBeLessThan(2)
 await button.click()
 await expect(page.locator('.preview-actions > span')).toHaveText('100%')
 await expect.poll(async()=>(await image.boundingBox())!.width).toBeLessThanOrEqual(box!.width)
 await expect.poll(async()=>(await image.boundingBox())!.height).toBeLessThanOrEqual(box!.height)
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
 await expect(page.locator('.preview-actions > span')).toHaveText('107%')
 for(let i=0;i<20;i++)await page.mouse.wheel(0,-120)
 await expect(page.locator('.preview-actions > span')).toHaveText('247%')
 await expect.poll(async()=>(await pane.locator('.pan-zoom-rotated').boundingBox())!.width).toBeGreaterThan(box!.width)
 await page.locator('.pdf-pages button').nth(1).click()
 await expect(page.locator('.pdf-pages button.selected')).toContainText('2')
 await expect(page.locator('.preview-actions > span')).toHaveText('100%')
 await expect.poll(()=>pane.locator('img').evaluate((e:HTMLImageElement)=>e.naturalWidth)).toBeGreaterThan(0)
 expect(errors).toEqual([])
})
