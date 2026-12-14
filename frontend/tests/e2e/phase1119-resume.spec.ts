import { test, expect } from '@playwright/test'
const id='72bcaed5-1ace-4545-949b-e149a77d82b7'
test('paused task with abnormal batches shows resume and resumes existing schedule only',async({page})=>{
 const actions:string[]=[]
 let taskStatus='PAUSED'
 await page.route('**/api/v1/**',async route=>{
  const url=new URL(route.request().url()),path=url.pathname,method=route.request().method()
  if(method!=='GET'){
   actions.push(path)
   if(path.endsWith('/schedule/start'))taskStatus='RUNNING'
   await route.fulfill({json:{data:{status:taskStatus}}});return
  }
  let data:any={items:[],total:0}
  if(path.endsWith('/phase10/environments'))data={items:[{code:'TEST',name:'测试环境',enabled:true}]}
  if(path.endsWith('/phase10/scenes'))data={items:[]}
  if(path.endsWith('/phase118/tasks'))data={items:[{task_id:id,dataset_name:'待恢复任务',recognition_date:'2026-12-10',environment_code:'TEST',
   status:taskStatus,batches:17,uploaded:17,environment_active_batches:5,max_active_batches:5,queued_batches:0,
   file_total:17,file_imported:9,blocked_batches:5,manual_reconciliation:true,exports:18,verified:18}]}
  await route.fulfill({json:{data}})
 })
 await page.goto('/recognition')
 const resume=page.getByRole('button',{name:'继续',exact:true})
 await expect(resume).toBeVisible()
 await resume.click()
 await expect(page.getByText('继续识别任务',{exact:true})).toBeVisible()
 await page.getByRole('button',{name:'取消',exact:true}).last().click()
 expect(actions).toHaveLength(0)
 await resume.click()
 await page.getByRole('button',{name:'确认继续'}).click()
 await expect.poll(()=>actions.length).toBe(1)
 expect(actions).toEqual(['/api/v1/phase11/api-tasks/'+id+'/schedule/start'])
 await expect(page.getByRole('button',{name:'暂停',exact:true})).toBeVisible()
})