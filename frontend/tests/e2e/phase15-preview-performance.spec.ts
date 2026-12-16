import { test, expect } from '@playwright/test'

test('preview interaction benchmark with 288 synthetic fields', async ({page}) => {
  await page.setViewportSize({width:1500,height:900})
  const id='11111111-1111-4111-8111-111111111111'
  const image='data:image/svg+xml,'+encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" width="2400" height="3200"><rect width="2400" height="3200" fill="white"/><text x="30" y="90" font-size="80">Synthetic document</text></svg>')
  const errors:string[]=[]
  page.on('pageerror',e=>errors.push(e.message))
  await page.route('**/api/v1/**', async route=>{
    const path=new URL(route.request().url()).pathname
    let data:any={items:[],total:0}
    if(path==='/api/v1/bills')data={items:[{id,stem:'synthetic',bill_type:'HG02-001',classification_state:'CLASSIFIED',annotation_state:'UNANNOTATED'}],total:1}
    if(path==='/api/v1/bills/summary')data={total:1,annotated:0,unannotated:1,not_required:0,exceptions:0}
    if(path.endsWith('/annotation'))data={id,stem:'synthetic',source:'RECOGNITION_RESULT',bill_type:'HG02-001',classification_state:'CLASSIFIED',annotation_state:'UNANNOTATED',ready:true,version:0,images:[{id:'a',name:'synthetic.png',url:image,size:100}],fields:Array.from({length:288},(_,i)=>({key:'f'+i,name:'Field '+i,value:'',needReview:false,candidates:[]})),tables:[]}
    await route.fulfill({json:{data}})
  })
  await page.goto('/annotation')
  const pane=page.locator('.pan-zoom-viewport')
  await expect(pane.locator('img')).toBeVisible()
  await expect.poll(()=>pane.locator('img').evaluate((e:HTMLImageElement)=>e.naturalWidth)).toBe(2400)
  const cdp=await page.context().newCDPSession(page)
  await cdp.send('Performance.enable')
  const before=await cdp.send('Performance.getMetrics')
  const result=await pane.evaluate(async el=>{
    const box=el.getBoundingClientRect()
    const frames:number[]=[]
    let running=true,last=performance.now(),request=0
    const loop=(now:number)=>{frames.push(now-last);last=now;if(running)request=requestAnimationFrame(loop)}
    request=requestAnimationFrame(loop)
    let updates=0
    const label=document.querySelector('.preview-actions > span')!
    const observer=new MutationObserver(()=>updates++)
    observer.observe(label,{childList:true,subtree:true,characterData:true})
    for(let i=0;i<60;i++){
      el.dispatchEvent(new WheelEvent('wheel',{deltaY:i<40?-120:120,clientX:box.left+box.width*.6,clientY:box.top+box.height*.6,bubbles:true,cancelable:true}))
      await new Promise<void>(resolve=>setTimeout(resolve,16))
    }
    await new Promise<void>(resolve=>setTimeout(resolve,180))
    running=false;cancelAnimationFrame(request);observer.disconnect()
    frames.sort((a,b)=>a-b)
    return {frames:frames.length,p95_ms:frames[Math.floor(frames.length*.95)],over25ms:frames.filter(x=>x>25).length,toolbarUpdates:updates}
  })
  const after=await cdp.send('Performance.getMetrics')
  const delta=(name:string)=>(after.metrics.find(x=>x.name===name)?.value||0)-(before.metrics.find(x=>x.name===name)?.value||0)
  console.log('PREVIEW_METRICS', JSON.stringify({...result,layoutCount:delta('LayoutCount'),styleCount:delta('RecalcStyleCount'),layoutMs:Math.round(delta('LayoutDuration')*1000),taskMs:Math.round(delta('TaskDuration')*1000)}))
  await expect(page.locator('.preview-actions > span')).toHaveText('240%')
  expect(errors).toEqual([])
})
