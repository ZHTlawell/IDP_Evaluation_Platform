import {test,expect} from '@playwright/test'
test('aggregation defaults on and fixed five-slot environment window warning',async({page})=>{
 const sent:any[]=[]
 await page.route('**/api/v1/**',async route=>{
  const path=new URL(route.request().url()).pathname
  let data:any={items:[],total:0}
  if(path.endsWith('/phase10/environments'))data={items:[{code:'TEST',name:'测试',enabled:true}]}
  if(path.endsWith('/phase10/scenes'))data={items:[{id:'00000000-0000-0000-0000-000000000010',name:'测试场景',enabled:true,environment_scene_ids:{TEST:'scene-fixture'}}]}
  if(path.endsWith('/phase118/tasks'))data={items:[{task_id:'old-task',dataset_name:'历史任务',recognition_date:'2026-12-09',environment_code:'TEST',status:'PAUSED',batches:13,uploaded:13,file_imported:0,file_total:13,blocked_batches:0,environment_active_batches:13,queued_batches:0}]}
  if(path.endsWith('/phase118/quick-start')&&route.request().method()==='POST'){
   sent.push(route.request().postDataJSON());data={task_id:'mock',source_files:10,batches:2}
  }else if(route.request().method()!=='GET'){throw Error('Unexpected write '+path)}
  await route.fulfill({json:{data}})
 })
 await page.goto('/recognition')
 await page.getByText('高级设置（可选）').click()
 await expect(page.locator('.advanced-fields .el-switch')).toHaveClass(/is-checked/)
 await expect(page.getByRole('spinbutton',{name:'最大在途批次'})).toHaveValue('5')
 await expect(page.getByRole('spinbutton',{name:'等待超时'})).toHaveValue('30')
 await expect(page.getByRole('spinbutton',{name:'轮询间隔'})).toHaveValue('10')
 await expect(page.getByRole('spinbutton',{name:'最大轮询次数'})).toHaveValue('360')
 await expect(page.getByText(/当前环境已占用 13\/5 个在途名额/)).toBeVisible()
 await page.getByPlaceholder('选择本机文件夹，也可以直接输入路径').fill('D:\\synthetic')
 await page.getByRole('button',{name:'开始识别'}).click()
 await page.getByRole('button',{name:'创建并启动',exact:true}).click()
 await expect.poll(()=>sent.length).toBe(1)
 expect(sent[0]).toMatchObject({case_aggregation:true,max_active_batches:5,wait_timeout_seconds:30,poll_interval_seconds:10,max_poll_attempts:360})
 for(const [name,value] of [['最大在途批次','3'],['等待超时','45'],['轮询间隔','5'],['最大轮询次数','120']]){
   const field=page.getByRole('spinbutton',{name})
   await field.fill(value!)
   await field.press('Tab')
 }
 await page.locator('.advanced-fields .el-switch').click()
 await page.getByRole('button',{name:'开始识别'}).click()
 await page.getByRole('button',{name:'创建并启动',exact:true}).click()
 await expect.poll(()=>sent.length).toBe(2)
 expect(sent[1]).toMatchObject({case_aggregation:false,max_active_batches:3,wait_timeout_seconds:45,poll_interval_seconds:5,max_poll_attempts:120})
 await expect(page.locator('.advanced-fields .el-switch')).toHaveClass(/is-checked/)
})
