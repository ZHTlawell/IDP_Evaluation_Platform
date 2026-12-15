<script setup lang="ts">
import {computed,onMounted,onUnmounted,ref,watch} from 'vue'
import {ElMessage,ElMessageBox} from 'element-plus'
import {apiGet,apiPost,apiDelete} from '../../api/client'
import PaginatedTable from '../../components/PaginatedTable.vue'

type Environment={code:string;name:string;enabled:boolean}
type Scene={id:string;name:string;enabled:boolean;environment_scene_ids:Record<string,string>}
type Task={task_id:string;dataset_name:string;recognition_date:string;environment_code?:string;status:string;stored_status?:string;batches:number;environment_active_batches?:number;max_active_batches?:number;queued_batches?:number;next_safe_action?:string;waiting_for_capacity?:boolean;in_flight?:boolean;uploaded:number;exports:number;verified:number;file_total:number;file_imported:number;blocked_batches:number;manual_reconciliation:boolean;last_action:string|null;last_result:string|null}
type DiagnosticBatch={batch_id:string;batch_no:string|null;upload_error_code?:string|null;upload_status:string;poll_status:string;aggregation_status:string|null;attempts:number;max_attempts:number;effective_case_status:string;cases:Array<{case_no:string;status:string;waiting_timeout?:boolean;late_completed?:boolean}>;exports:Array<{content_type:string;status:string;error_code:string|null;artifact_status:string|null}>;problems:string[]}
type Diagnostics={task_id:string;counts:Record<string,number>;batches:DiagnosticBatch[]}
type ScheduleEvent={action:string;result:string;created_at:string}
const environments=ref<Environment[]>([])
const scenes=ref<Scene[]>([])
const tasks=ref<Task[]>([])
const activeDiagnosticsId=ref('')
const taskDiagnostics=ref<Diagnostics|null>(null)
const scheduleEvents=ref<ScheduleEvent[]>([])
const diagnosticLoading=ref(false)
const drawerOpen=ref(false)
const activeTab=ref('batches')
const taskQuery=ref('')
const statusFilter=ref('')
const taskError=ref('')
const actionBusy=ref('')
const taskName=(name:string)=>name.replace(/^AUTO_/,'').replace(/_[a-f0-9]{12}$/i,'')
const visibleTasks=computed(()=>tasks.value.filter(t=>{
 const q=taskQuery.value.trim().toLowerCase()
 return (!q||taskName(t.dataset_name).toLowerCase().includes(q)||t.task_id.toLowerCase().includes(q))
  &&(!statusFilter.value||t.status===statusFilter.value)
}))
const progress=(t:Task)=>t.file_total?Math.round(t.file_imported/t.file_total*100):0
const statusLabel=(s:string)=>({RUNNING:'运行中',PAUSED:'已暂停',BLOCKED:'需处理',COMPLETED:'已完成',NOT_STARTED:'未开始'} as Record<string,string>)[s]||s
const statusType=(s:string)=>({RUNNING:'primary',PAUSED:'info',BLOCKED:'warning',COMPLETED:'success'} as Record<string,string>)[s]||'info'
const problemLabel=(s:string)=>({CASE_EXCEPTION:'案件异常',CASE_WAIT_TIMEOUT:'案件等待超时（本地跳过）',AGGREGATION_WAIT_BUDGET_EXHAUSTED:'集约等待预算耗尽（本地补位，远端状态未确认）',SCHEDULER_STEP_FAILED:'调度步骤失败（人工核对）',EXPORT_REQUEST_IN_FLIGHT:'导出请求中断风险（禁止重复 POST）',EXPORT_DOWNLOADED_UNVERIFIED:'已下载 ZIP 待校验',EMPTY_ZIP:'空 ZIP',EXPORT_REQUEST_UNKNOWN:'导出待核对',EXPORT_PENDING:'导出处理中',INVALID_ZIP:'ZIP 无效',UPLOAD_UNKNOWN_NO_DIAGNOSTICS:'历史上传结果未知（无错误日志，禁止自动重传）',UPLOAD_HTTP_401:'上传鉴权失败（HTTP 401，需核对远端）',UPLOAD_HTTP_403:'上传权限不足（HTTP 403，需核对远端）',UPLOAD_HTTP_400:'上传请求异常（HTTP 400，需核对远端）',UPLOAD_HTTP_500:'上传服务异常（HTTP 500，需核对远端）',UPLOAD_CONNECT_ERROR:'上传连接失败（需核对远端）',UPLOAD_READ_TIMEOUT:'上传响应超时（需核对远端）',UPLOAD_RESPONSE_CONTRACT_ERROR:'上传响应格式异常（需核对远端）',UPLOAD_INVALID_RESPONSE:'上传响应内容异常（需核对远端）',UPLOAD_TRANSPORT_ERROR:'上传网络异常（需核对远端）',UPLOAD_EXECUTION_ERROR:'上传执行异常（需核对远端）'} as Record<string,string>)[s]||s
const exportLabel=(s:string)=>({PREPROCESSED:'前处理图片',VERIFICATION_RESULTS:'识别结果'} as Record<string,string>)[s]||s
const folder=ref('')
const sourceKind=ref<'LOCAL_DIRECTORY'|'CUSTOMER_X'>('LOCAL_DIRECTORY')
const environment=ref('TEST')
const scene=ref('')
const batchSize=ref(5)
const maxActive=ref(5),waitTimeout=ref(30),pollInterval=ref(10),maxPollAttempts=ref(360)
const aggregated=ref(true)
const dateValue=ref(new Date().toLocaleDateString('sv-SE'))
const busy=ref(false)
const picking=ref(false)
const details=ref<string[]>([])
let refreshTimer:ReturnType<typeof setInterval>|null=null

const availableScenes=computed(()=>scenes.value.filter(s=>s.enabled&&!!s.environment_scene_ids[environment.value]))
const selectedScene=computed(()=>availableScenes.value.find(s=>s.id===scene.value))
const environmentActive=computed(()=>Math.max(0,...tasks.value.filter(t=>t.environment_code===environment.value).map(t=>t.environment_active_batches??0)))
async function loadConfig(){
 try{
  const [e,s]=await Promise.all([
   apiGet<{items:Environment[]}>('/phase10/environments'),
   apiGet<{items:Scene[]}>('/phase10/scenes')
  ])
  environments.value=e.items.filter(x=>x.enabled)
  scenes.value=s.items
  if(!environments.value.some(x=>x.code===environment.value))
   environment.value=environments.value[0]?.code??''
  if(availableScenes.value.length===1)scene.value=availableScenes.value[0].id
 }catch(err){ElMessage.error(err instanceof Error?err.message:String(err))}
}
async function refreshTasks(){
 try{
  const r=await apiGet<{items:Task[]}>('/phase118/tasks')
  tasks.value=r.items
  taskError.value=''
 }catch(err){
  // Keep last known rows, but tell the user they are no longer fresh.
  taskError.value='任务状态刷新失败，当前展示上次结果：'+(err instanceof Error?err.message:String(err))
 }
}
async function showDiagnostics(taskId:string){
 activeDiagnosticsId.value=taskId
 drawerOpen.value=true
 activeTab.value='batches'
 diagnosticLoading.value=true
 taskDiagnostics.value=null
 scheduleEvents.value=[]
 try{
  const [data,events]=await Promise.all([
   apiGet<Diagnostics>('/phase118/tasks/'+taskId+'/diagnostics'),
   apiGet<{items:ScheduleEvent[]}>('/phase11/api-tasks/'+taskId+'/schedule/events')
  ])
  if(activeDiagnosticsId.value!==taskId||!drawerOpen.value)return
  taskDiagnostics.value=data
  scheduleEvents.value=events.items
 }catch(err){ElMessage.error(err instanceof Error?err.message:String(err))}
 finally{diagnosticLoading.value=false}
}
async function pickFolder(){
 picking.value=true
 try{
  const uri='/datasets/pick-local-folder'+(sourceKind.value==='CUSTOMER_X'?'?allow_customer=true':'')
  const result=await apiPost<{path:string|null;cancelled:boolean;source_kind:string}>(uri)
  if(!result.cancelled&&result.path){
   if(result.source_kind!==sourceKind.value){
    ElMessage.warning('所选目录类型与数据源不一致，请重新选择')
   }else{folder.value=result.path}
  }
 }catch(err){ElMessage.error(err instanceof Error?err.message:String(err))}
 finally{picking.value=false}
}
async function startTask(){
 if(![maxActive.value,waitTimeout.value,pollInterval.value,maxPollAttempts.value,batchSize.value].every(v=>Number.isInteger(v)&&v>0)){ElMessage.warning("请填写有效的调度参数");return}
 if(!folder.value.trim()||!scene.value||!environment.value){
  ElMessage.warning('请选择本地测试集目录、环境及业务场景')
  return
 }
 busy.value=true
 try{
  await ElMessageBox.confirm(
   '将扫描选中目录，并向 '+environment.value+' 环境自动上传、轮询和导出。上传不可重复提交。确认开始？',
   '创建并启动真实识别任务',
   {type:'warning',confirmButtonText:'创建并启动',cancelButtonText:'取消'})
  const result=await apiPost<{task_id:string;source_files:number;batches:number}>('/phase118/quick-start',{
   source_root:folder.value,source_kind:sourceKind.value,environment_code:environment.value,scene_id:scene.value,
   recognition_date:dateValue.value,batch_size:batchSize.value,case_aggregation:aggregated.value,
   max_active_batches:maxActive.value,wait_timeout_seconds:waitTimeout.value,poll_interval_seconds:pollInterval.value,max_poll_attempts:maxPollAttempts.value
  })
  ElMessage.success('已创建任务：'+result.source_files+' 份文件 / '+result.batches+' 个批次')
  aggregated.value=true
  await refreshTasks()
 }catch(err){if(err!=='cancel')ElMessage.error(err instanceof Error?err.message:String(err))}
 finally{busy.value=false}
}
async function deleteTask(t:Task){
 if(t.stored_status==='RUNNING'||t.status==='RUNNING'){ElMessage.warning('请先暂停正在运行的任务');return}
 const uncertainty=t.blocked_batches>0||t.manual_reconciliation
 const lines=[
  '测试集：'+taskName(t.dataset_name),
  '识别日期：'+t.recognition_date,
  '任务文件：'+t.file_total+' 份；上传批次：'+t.batches+' 个',
  '将清理本地识别任务及其关联记录，保留原始文件和标准答案。',
  '远端已接收的批次不会取消，删除后再次上传可能产生重复。',
  uncertainty?'存在 '+t.blocked_batches+' 个异常/未知批次；审计记录将保留，须人工核对远端。':'此操作不可撤销。'
 ]
 try{
  await ElMessageBox.confirm(lines.join('\n'),'确认删除识别任务',{
   type:'warning',dangerouslyUseHTMLString:false,confirmButtonText:'确认删除',cancelButtonText:'取消',
   customStyle:{whiteSpace:'pre-line'}
  })
 }catch{return}
 actionBusy.value=t.task_id
 try{
  const result=await apiDelete<{unknown_uploads:number;remote_batches_not_cancelled:number}>('/phase118/tasks/'+t.task_id)
  ElMessage.success('已删除本地任务'+(result.unknown_uploads?'；'+result.unknown_uploads+' 个未知上传待远端核对':''))
  if(activeDiagnosticsId.value===t.task_id){drawerOpen.value=false;activeDiagnosticsId.value=''}
  await refreshTasks()
 }catch(err){ElMessage.error(err instanceof Error?err.message:String(err))}
 finally{actionBusy.value=''}
}
async function pauseTask(taskId:string){
 actionBusy.value=taskId
 try{await apiPost('/phase11/api-tasks/'+taskId+'/schedule/pause');ElMessage.success('任务已暂停');await refreshTasks()}
 catch(err){ElMessage.error(err instanceof Error?err.message:String(err))}
 finally{actionBusy.value=''}
}
async function resumeTask(t:Task){
 if(t.status!=='PAUSED'){ElMessage.warning('仅已暂停的任务可以继续');return}
 if(t.blocked_batches>0||t.manual_reconciliation){
  // Batch-level problems do not automatically make the entire PAUSED task
  // unsafe. The backend guards unknown requests, leases and blocked schedules.
  ElMessage.warning('存在需核对的异常批次；恢复后只继续安全步骤，不会重发未知请求。')
 }
 try{
  await ElMessageBox.confirm(
   '继续当前任务的未完成步骤。已上传、结果未知及异常批次不会自动重新上传，仍需人工核对；请确认当前环境可用。',
   '继续识别任务',
   {type:'warning',confirmButtonText:'确认继续',cancelButtonText:'取消'})
 }catch{return}
 actionBusy.value=t.task_id
 try{
  await apiPost('/phase11/api-tasks/'+t.task_id+'/schedule/start')
  ElMessage.success('任务已恢复运行；异常批次仍保留待核对')
  await refreshTasks()
 }catch(err){ElMessage.error(err instanceof Error?err.message:String(err))}
 finally{actionBusy.value=''}
}
async function recoverSafePoll(t:Task){
 if(t.status!=='BLOCKED'||t.last_action!=='poll'||t.last_result!=='INTERRUPTED_STEP_RECONCILE'||t.in_flight){
  ElMessage.warning('当前任务不符合安全轮询恢复条件');return
 }
 try{
  await ElMessageBox.confirm(
   '仅将已中断的案件查询 GET 状态恢复为待继续，不触发任何 IDP 请求，不重传上传或导出。恢复后请人工检查，再点击“继续”。',
   '安全恢复中断轮询',
   {type:'warning',confirmButtonText:'恢复到暂停',cancelButtonText:'取消'})
 }catch{return}
 actionBusy.value=t.task_id
 try{
  await apiPost('/phase11/api-tasks/'+t.task_id+'/schedule/recover-poll')
  ElMessage.success('轮询状态已安全恢复到暂停；请核对后继续')
  await refreshTasks()
 }catch(err){ElMessage.error(err instanceof Error?err.message:String(err))}
 finally{actionBusy.value=''}
}
watch(environment,()=>{
 if(!availableScenes.value.some(s=>s.id===scene.value))
  scene.value=availableScenes.value.length===1?availableScenes.value[0].id:''
})
onMounted(()=>{void loadConfig();void refreshTasks();refreshTimer=setInterval(()=>{void refreshTasks()},5000)})
onUnmounted(()=>{if(refreshTimer)clearInterval(refreshTimer)})
</script>
<template>
  <section class="task-card" aria-label="一键自动识别">
    <div class="task-card-heading">
      <div><h2>新建识别任务</h2><p>选择目录和业务场景，自动完成上传、识别与结果导入。</p></div>
    </div>
    <div class="recognition-form">
      <div class="field field-full">
        <label>测试集目录 <span class="required">*</span></label>
        <el-radio-group v-model="sourceKind" @change="folder=''">
          <el-radio value="LOCAL_DIRECTORY">本机目录</el-radio>
          <el-radio value="CUSTOMER_X">客户 X 盘（授权只读，21:00 前）</el-radio>
        </el-radio-group>
        <el-input v-model="folder" clearable :placeholder="sourceKind==='CUSTOMER_X'?'选择 X:\\ 授权目录，也可以直接输入路径':'选择本机文件夹，也可以直接输入路径'">
          <template #append><el-button :loading="picking" @click="pickFolder">选择目录</el-button></template>
        </el-input>
      </div>
      <div class="field">
        <label>API 环境 <span class="required">*</span></label>
        <el-select v-model="environment" style="width:100%">
          <el-option v-for="e in environments" :key="e.code" :label="e.name+' ('+e.code+')'" :value="e.code"/>
        </el-select>
      </div>
      <div class="field">
        <label>业务场景 <span class="required">*</span></label>
        <el-select v-model="scene" filterable placeholder="选择业务场景" style="width:100%">
          <el-option v-for="s in availableScenes" :key="s.id" :label="s.name" :value="s.id"/>
        </el-select>
        <small v-if="selectedScene" class="field-hint">Scene ID：{{selectedScene.environment_scene_ids[environment]}}</small>
      </div>
      <div class="field">
        <label>识别日期</label>
        <el-date-picker v-model="dateValue" type="date" value-format="YYYY-MM-DD" style="width:100%"/>
      </div>
    </div>
    <el-collapse v-model="details" class="advanced-settings">
      <el-collapse-item name="advanced" title="高级设置（可选）">
        <div class="advanced-fields">
          <div class="field">
            <label>每批文件数</label>
            <el-input-number v-model="batchSize" :min="1" :max="10"/>
          </div>
          <div class="field">
            <label>案件集约</label>
            <el-switch v-model="aggregated" active-text="启用"/>
          </div>
          <div class="field"><label>最大在途批次</label><el-input-number v-model="maxActive" :min="1" :max="5" :precision="0" aria-label="最大在途批次"/><small class="field-hint">同环境共享名额</small></div>
          <div class="field"><label>等待超时（秒）</label><el-input-number v-model="waitTimeout" :min="1" :max="3600" :precision="0" aria-label="等待超时"/><small class="field-hint">仅持续 WAITING</small></div>
          <div class="field"><label>轮询间隔（秒）</label><el-input-number v-model="pollInterval" :min="1" :max="3600" :precision="0" aria-label="轮询间隔"/></div>
          <div class="field"><label>最大轮询次数</label><el-input-number v-model="maxPollAttempts" :min="1" :max="10000" :precision="0" aria-label="最大轮询次数"/></div>
        </div>
      </el-collapse-item>
    </el-collapse>
    <el-alert v-if="environmentActive>=maxActive" type="warning" :closable="false" show-icon :title="`当前环境已占用 ${environmentActive}/${maxActive} 个在途名额，新批次将等待远端完成或人工核对。`" style="margin-top:12px"/>
    <div class="form-actions">
      <p>真实上传须经确认；同环境共享并发名额；历史未完成及上传结果未知的批次仍占用名额。</p>
      <el-button type="primary" size="large" :loading="busy" :disabled="!folder.trim()||!scene||!environment||!dateValue" @click="startTask">开始识别</el-button>
    </div>
  </section>

  <section class="task-card" aria-label="任务列表">
    <div class="task-card-heading">
      <div><h2>任务列表</h2><p>自动刷新进度，详细批次和日志请进入任务详情。</p></div>
      <el-button size="small" @click="refreshTasks">刷新</el-button>
    </div>
    <div class="task-filters">
      <el-input v-model="taskQuery" clearable placeholder="搜索测试集或任务 ID" style="max-width:290px"/>
      <el-select v-model="statusFilter" style="width:148px" placeholder="全部状态">
        <el-option value="" label="全部状态"/>
        <el-option label="运行中" value="RUNNING"/>
        <el-option label="已暂停" value="PAUSED"/>
        <el-option label="需处理" value="BLOCKED"/>
        <el-option label="已完成" value="COMPLETED"/>
      </el-select>
    </div>
    <el-alert v-if="taskError" type="warning" :title="taskError" :closable="false" class="task-error"/>
    <PaginatedTable :data="visibleTasks" :reset-key="taskQuery+'|'+statusFilter" border size="small" max-height="500" empty-text="暂无识别任务">
      <el-table-column label="测试集" min-width="175">
        <template #default="{row}">
          <div class="task-name" :title="row.dataset_name">{{taskName(row.dataset_name)}}</div>
          <small class="muted">{{row.recognition_date}}</small>
        </template>
      </el-table-column>
      <el-table-column label="环境" width="100"><template #default="{row}">{{row.environment_code||'—'}}</template></el-table-column>
      <el-table-column label="状态" width="102">
        <template #default="{row}"><el-tag :type="statusType(row.status)" effect="plain" size="small">{{statusLabel(row.status)}}</el-tag></template>
      </el-table-column>
      <el-table-column label="执行进度" min-width="175">
        <template #default="{row}">
          <div class="progress-line"><span>上传 {{row.uploaded}}/{{row.batches}}</span><span>入库 {{row.file_imported}}/{{row.file_total}}</span></div>
          <small v-if="row.waiting_for_capacity" class="muted">等待批次名额（{{row.environment_active_batches}}/{{row.max_active_batches}}）</small>
          <el-progress :percentage="progress(row)" :stroke-width="6" :show-text="false" />
        </template>
      </el-table-column>
      <el-table-column label="异常批次" width="100">
        <template #default="{row}"><strong :class="{ 'has-issues':row.blocked_batches>0 }">{{row.blocked_batches}}</strong></template>
      </el-table-column>
      <el-table-column label="操作" width="210">
        <template #default="{row}">
          <el-button link type="primary" @click="showDiagnostics(row.task_id)">详情</el-button>
          <el-button v-if="row.stored_status==='RUNNING'||row.status==='RUNNING'" link :loading="actionBusy===row.task_id" @click="pauseTask(row.task_id)">暂停</el-button>
          <el-button v-else-if="row.status==='PAUSED'" link type="primary" :loading="actionBusy===row.task_id" @click="resumeTask(row)">继续</el-button>
          <el-button v-else-if="row.status==='BLOCKED'&&row.last_action==='poll'&&row.last_result==='INTERRUPTED_STEP_RECONCILE'&&!row.in_flight" link type="warning" :loading="actionBusy===row.task_id" @click="recoverSafePoll(row)">恢复轮询</el-button>
          <el-button v-if="row.stored_status!=='RUNNING'&&row.status!=='RUNNING'" link type="danger" :disabled="!!actionBusy" :loading="actionBusy===row.task_id" @click="deleteTask(row)">删除</el-button>
        </template>
      </el-table-column>
    </PaginatedTable>
  </section>

  <el-drawer v-model="drawerOpen" title="任务详情" :size="'min(980px, 95vw)'" append-to-body>
    <template v-if="taskDiagnostics">
      <div class="drawer-subtitle">任务 ID：{{activeDiagnosticsId}}
        <router-link :to="{path:'/logs',query:{task_id:activeDiagnosticsId}}" style="margin-left:14px">查看关联运行日志</router-link>
      </div>
      <div class="drawer-overview">
        <div><span>环境在途批次 / 上限</span><strong>{{tasks.find(t=>t.task_id===activeDiagnosticsId)?.environment_active_batches??'—'}} / {{tasks.find(t=>t.task_id===activeDiagnosticsId)?.max_active_batches??'—'}}</strong></div>
        <div><span>待上传批次</span><strong>{{tasks.find(t=>t.task_id===activeDiagnosticsId)?.queued_batches??'—'}}</strong></div>
        <div><span>下一安全动作</span><strong>{{tasks.find(t=>t.task_id===activeDiagnosticsId)?.next_safe_action||'—'}}</strong></div>
        <div><span>上传批次</span><strong>{{tasks.find(t=>t.task_id===activeDiagnosticsId)?.uploaded||0}} / {{tasks.find(t=>t.task_id===activeDiagnosticsId)?.batches||0}}</strong></div>
        <div><span>案件完成</span><strong>{{taskDiagnostics.counts.COMPLETED||0}} / {{Object.values(taskDiagnostics.counts).reduce((a,b)=>a+b,0)}}</strong></div>
        <div><span>有效 ZIP</span><strong>{{tasks.find(t=>t.task_id===activeDiagnosticsId)?.verified||0}} / {{tasks.find(t=>t.task_id===activeDiagnosticsId)?.exports||0}}</strong></div>
        <div><span>入库文件</span><strong>{{tasks.find(t=>t.task_id===activeDiagnosticsId)?.file_imported||0}} / {{tasks.find(t=>t.task_id===activeDiagnosticsId)?.file_total||0}}</strong></div>
      </div>
      <el-alert v-if="tasks.find(t=>t.task_id===activeDiagnosticsId)?.manual_reconciliation" title="存在需人工核对的批次，状态不明的上传和导出不会自动重发。" :closable="false" type="warning" style="margin:12px 0"/>
      <el-tabs v-model="activeTab">
        <el-tab-pane label="批次明细" name="batches">
          <PaginatedTable :data="taskDiagnostics.batches" border size="small" max-height="480">
            <el-table-column label="IDP 批次" prop="batch_no" min-width="180"/>
            <el-table-column label="案件状态" min-width="175">
              <template #default="{row}"><div v-for="c in row.cases" :key="c.case_no">{{c.case_no}} · <strong>{{c.status}}</strong><el-tag v-if="c.waiting_timeout" type="warning" size="small">等待超时 · 未确认远端结束</el-tag><el-tag v-if="c.late_completed" type="success" size="small">迟到完成</el-tag></div><span v-if="!row.cases.length">—</span></template>
            </el-table-column>
            <el-table-column label="轮询" width="135"><template #default="{row}">{{row.poll_status}} · {{row.attempts}}/{{row.max_attempts}}</template></el-table-column>
            <el-table-column label="异常" min-width="170">
              <template #default="{row}"><el-tag v-for="problem in row.problems" :key="problem" type="warning" size="small" style="margin:2px">{{problemLabel(problem)}}</el-tag><span v-if="!row.problems.length">—</span></template>
            </el-table-column>
          </PaginatedTable>
        </el-tab-pane>
        <el-tab-pane :label="'异常记录 ('+taskDiagnostics.batches.filter(b=>b.problems.length).length+')'" name="issues">
          <PaginatedTable :data="taskDiagnostics.batches.filter(b=>b.problems.length)" border size="small" max-height="480">
            <el-table-column label="批次" prop="batch_no" min-width="180"/>
            <el-table-column label="异常原因" min-width="185">
              <template #default="{row}"><div v-for="problem in row.problems" :key="problem">{{problemLabel(problem)}} <small class="muted">({{problem}})</small></div></template>
            </el-table-column>
            <el-table-column label="导出状态" min-width="220">
              <template #default="{row}"><div v-for="e in row.exports" :key="e.content_type">{{exportLabel(e.content_type)}}：{{e.status}}<span v-if="e.error_code"> · {{e.error_code}}</span><span v-if="e.artifact_status&&e.artifact_status!=='NONEMPTY'"> · {{e.artifact_status}}</span></div><span v-if="!row.exports.length">—</span></template>
            </el-table-column>
          </PaginatedTable>
        </el-tab-pane>
        <el-tab-pane label="执行日志" name="logs">
          <PaginatedTable :data="scheduleEvents" border size="small" max-height="480" empty-text="暂无执行日志">
            <el-table-column prop="created_at" label="时间" min-width="175"/>
            <el-table-column prop="action" label="操作" min-width="180"/>
            <el-table-column prop="result" label="执行结果" min-width="160"/>
          </PaginatedTable>
        </el-tab-pane>
      </el-tabs>
    </template>
    <el-skeleton v-else-if="diagnosticLoading" :rows="7" animated/>
    <el-empty v-else description="未能读取任务详情"/>
  </el-drawer>
</template>

<style scoped>
.task-card{background:#fff;border:1px solid #e2e8f0;border-radius:12px;padding:20px 22px;margin-bottom:16px}
.task-card-heading{display:flex;justify-content:space-between;align-items:flex-start;gap:16px;margin-bottom:18px}
.task-card-heading h2{font-size:16px;font-weight:650;margin:0;color:#0f172a}
.task-card-heading p{font-size:12px;color:#64748b;margin:6px 0 0}
.recognition-form{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px 18px}
.field{display:flex;flex-direction:column;gap:6px;min-width:0}
.field-full{grid-column:1 / -1}
.field label{font-size:12px;color:#475569;font-weight:500}
.required,.has-issues{color:#dc2626}
.field-hint{font-size:11px;color:#64748b;overflow-wrap:anywhere}
.advanced-settings{margin-top:14px}
.advanced-fields{display:flex;flex-wrap:wrap;gap:18px;padding:9px 0}
.readonly-setting{font-size:12px;color:#64748b}
.form-actions{display:flex;justify-content:space-between;align-items:center;gap:16px;margin-top:14px}
.form-actions p{margin:0;font-size:11px;color:#94a3b8}
.task-filters{display:flex;gap:10px;align-items:center;margin-bottom:14px}
.task-name{font-weight:600;color:#1f2937;word-break:break-word}
.muted{font-size:11px;color:#94a3b8}
.progress-line{display:flex;justify-content:space-between;font-size:11px;color:#64748b;margin-bottom:6px;gap:8px}
.drawer-subtitle{font-size:12px;color:#94a3b8;overflow-wrap:anywhere;margin-bottom:14px}
.drawer-overview{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px}
.drawer-overview>div{padding:12px;border-radius:8px;border:1px solid #e2e8f0}
.drawer-overview span{display:block;font-size:11px;color:#64748b;margin-bottom:6px}
.drawer-overview strong{font-size:19px;color:#0f172a}
.task-error{margin-bottom:12px}
@media(max-width:760px){.recognition-form{grid-template-columns:1fr}.form-actions{flex-direction:column;align-items:stretch}.drawer-overview{grid-template-columns:repeat(2,minmax(0,1fr))}}
</style>
