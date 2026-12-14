<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { apiGet, apiPost } from '../../api/client'
import PaginatedTable from '../../components/PaginatedTable.vue'

type Env={code:string;name:string;enabled:boolean}
type Scene={id:string;name:string;enabled:boolean;version:number;bill_type_codes:string[];environment_scene_ids:Record<string,string>}
type BillType={code:string;name:string;enabled:boolean}
type Binding={id:string;bill_type_code:string;environment_code:string;scene_id:string;scene_name:string|null;remote_scene_id:string|null;is_default:boolean;scene_enabled:boolean}
type SourceRoute={source_file_id:string;bill_type_code:string|null;scene_id:string;scene_name:string;remote_scene_id:string;relative_path:string}
type Draft={id:string;dataset_id:string;recognition_date:string;status:string;snapshot:{scene_name:string;environment_code:string;file_manifest:Array<{id:string;relative_path:string}>;remote_scene_id:string;routing_mode?:string;external_calls:number}}
type Plan={task_id:string;draft_id:string;status:string}
type UploadBatch={id:string;batch_no:string|null;scene_id:string;status:string;file_count:number;files:Array<{relative_path:string}>}
type ExportSlot={id:string;batch_id:string;case_no:string;content_type:string;status:string;external_task_id:string|null;zip_path:string|null;sha256:string|null;zip_size:number|null}
type CaseRow={case_no:string;case_status:string}
type PollBatch={batch_id:string;batch_no:string|null;upload_status:string;status:string;aggregation_status:string|null;attempts:number;max_attempts:number;total_cases:number;completed_cases:number;last_error_code:string|null;cases:CaseRow[]}
const props=defineProps<{datasetId:string;recognitionDate:string;fileIds:string[];allFileCount:number}>()
const envs=ref<Env[]>([]),scenes=ref<Scene[]>([]),drafts=ref<Draft[]>([])
const billTypes=ref<BillType[]>([]),bindings=ref<Binding[]>([]),autoRoute=ref(false)
const overrides=ref<Record<string,string>>({}),billTypeChoices=ref<Record<string,string>>({}),routePreview=ref<SourceRoute[]>([])
const sourceFiles=ref<Array<{id:string;relative_path:string;form:string|null}>>([])
const env=ref(''),sceneId=ref(''),batchSize=ref(1),concurrency=ref(1),aggregated=ref(false)
const selectedScene=computed(()=>scenes.value.find(s=>s.id===sceneId.value))
const availableScenes=computed(()=>scenes.value.filter(s=>s.enabled&&s.environment_scene_ids[env.value]))
const sceneChoices=(code:string|null)=>{
 const matching=bindings.value.filter(b=>b.environment_code===env.value&&b.scene_enabled&&(!code||b.bill_type_code===code))
 return matching.filter((b,i)=>matching.findIndex(x=>x.scene_id===b.scene_id)===i)
}
const effectiveBillType=(file:{id:string;form:string|null})=>billTypeChoices.value[file.id]||file.form||null
const scopedFiles=computed(()=>sourceFiles.value.filter(f=>!props.fileIds.length||props.fileIds.includes(f.id)))
const routeOf=(fileId:string)=>routePreview.value.find(r=>r.source_file_id===fileId)
const saving=ref(false),preparing=ref(''),planning=ref(''),initializing=ref(''),exportPlanning=ref(''),importing=ref(''),previewing=ref(false)
const prepared=ref<Plan[]>([])
const batchRecords=ref<Record<string,UploadBatch[]>>({})
const pollRecords=ref<Record<string,PollBatch[]>>({})
type ImportStatus={task_id:string;status:string;items_total:number;items_imported:number;bills_total:number;issues_total:number}
const exportRecords=ref<Record<string,ExportSlot[]>>({})
const importRecords=ref<Record<string,ImportStatus>>({})
const liveBusy=ref('')
const preflightRecords=ref<Record<string,{environment_code:string;endpoint_host:string;ready_to_upload:number;file_count:number}>>({})
type ScheduleStatus={status:string;last_action:string|null;last_result:string|null;manual_reconciliation:boolean;batches:number;uploaded:number;exports:number;verified:number}
const schedules=ref<Record<string,ScheduleStatus>>({})
async function refresh(){
 try{
  const [e,s,d,plans,b,links]=await Promise.all([
   apiGet<{items:Env[]}>('/phase10/environments'),
   apiGet<{items:Scene[]}>('/phase10/scenes'),
   apiGet<{items:Draft[]}>('/phase10/drafts'),
   apiGet<{items:Plan[]}>('/phase10/api-tasks'),
   apiGet<{items:BillType[]}>('/phase10/bill-types'),
   apiGet<{items:Binding[]}>('/phase10/scene-bindings')])
  envs.value=e.items;scenes.value=s.items;drafts.value=d.items;prepared.value=plans.items;billTypes.value=b.items;bindings.value=links.items
  const currentDatasetId=props.datasetId
  if(currentDatasetId){
   const all:Array<{id:string;relative_path:string;form:string|null}>=[]
   for(let page=1;;page++){
    const response=await apiGet<{items:Array<{id:string;relative_path:string;form:string|null}>;total:number}>('/datasets/'+currentDatasetId+'/files?page='+page+'&page_size=200')
    all.push(...response.items)
    if(all.length>=response.total||!response.items.length)break
   }
   if(props.datasetId===currentDatasetId)sourceFiles.value=all
  }else if(props.datasetId===currentDatasetId)sourceFiles.value=[]
  const records=await Promise.all(plans.items.map(async plan=>{
   const [batches,polls,exports,importStatus,schedule]=await Promise.all([
    apiGet<{items:UploadBatch[]}>('/phase10/api-tasks/'+plan.task_id+'/upload-batches'),
    apiGet<{items:PollBatch[]}>('/phase10/api-tasks/'+plan.task_id+'/case-polling'),
    apiGet<{items:ExportSlot[]}>('/phase10/api-tasks/'+plan.task_id+'/export-slots'),
    apiGet<ImportStatus>('/phase10/api-tasks/'+plan.task_id+'/import-status'),
    apiGet<ScheduleStatus>('/phase11/api-tasks/'+plan.task_id+'/schedule')])
   return {taskId:plan.task_id,batches:batches.items,polls:polls.items,exports:exports.items,importStatus,schedule}
  }))
  batchRecords.value=Object.fromEntries(records.map(r=>[r.taskId,r.batches]))
  pollRecords.value=Object.fromEntries(records.map(r=>[r.taskId,r.polls]))
  exportRecords.value=Object.fromEntries(records.map(r=>[r.taskId,r.exports]))
  importRecords.value=Object.fromEntries(records.map(r=>[r.taskId,r.importStatus]))
  schedules.value=Object.fromEntries(records.map(r=>[r.taskId,r.schedule]))
  if(!envs.value.some(x=>x.code===env.value&&x.enabled))env.value=envs.value.find(x=>x.enabled)?.code??''
  if(!availableScenes.value.some(x=>x.id===sceneId.value))sceneId.value=availableScenes.value[0]?.id??''
 }catch(e){ElMessage.error(e instanceof Error?e.message:String(e))}
}
function cleanSceneOverrides(){
 return Object.fromEntries(Object.entries(overrides.value).filter(([,id])=>typeof id==='string'&&id.trim()))
}
function cleanBillTypeChoices(){
 return Object.fromEntries(Object.entries(billTypeChoices.value).filter(([,code])=>typeof code==='string'&&code.trim()))
}
async function previewRoutes(){
 previewing.value=true
 try{
  const response=await apiPost<{items:SourceRoute[]}>('/phase10/routes/preview',{
   dataset_id:props.datasetId,environment_code:env.value,
   ...(props.fileIds.length?{source_file_ids:props.fileIds}:{}),
   file_scene_overrides:cleanSceneOverrides(),
   file_bill_types:cleanBillTypeChoices()
  })
  routePreview.value=response.items
  ElMessage.success('已解析 '+response.items.length+' 个文件的业务场景（未上传）')
 }catch(e){routePreview.value=[];ElMessage.error(e instanceof Error?e.message:String(e))}
 finally{previewing.value=false}
}
async function save(){
 saving.value=true
 try{
  await apiPost('/phase10/drafts',{
   dataset_id:props.datasetId,recognition_date:props.recognitionDate,
   scene_id:autoRoute.value?routePreview.value[0]?.scene_id:sceneId.value,
   environment_code:env.value,auto_route:autoRoute.value,
   file_scene_overrides:autoRoute.value?cleanSceneOverrides():{},
   file_bill_types:autoRoute.value?cleanBillTypeChoices():{},
   ...(props.fileIds.length?{source_file_ids:props.fileIds}:{}),
   batch_size:batchSize.value,concurrency:concurrency.value,
   case_aggregation:aggregated.value,
   export_types:['PREPROCESSED','VERIFICATION_RESULTS']
  })
  ElMessage.success('任务配置已保存，尚未执行真实 API 上传')
  routePreview.value=[]
  await refresh()
 }catch(e){ElMessage.error(e instanceof Error?e.message:String(e))}
 finally{saving.value=false}
}
async function prepareDraft(row:Draft){
 preparing.value=row.id
 try{
  await apiPost('/phase10/drafts/'+row.id+'/prepare')
  ElMessage.success('已生成正式 API 任务（PREPARED），尚未上传')
  await refresh()
 }catch(e){ElMessage.error(e instanceof Error?e.message:String(e))}
 finally{preparing.value=''}
}
async function planBatches(taskId:string){
 planning.value=taskId
 try{
  const result=await apiPost<{total:number}>('/phase10/api-tasks/'+taskId+'/upload-batches/plan')
  ElMessage.success('已生成 '+result.total+' 个批次意图，尚未上传')
  await refresh()
 }catch(e){ElMessage.error(e instanceof Error?e.message:String(e))}
 finally{planning.value=''}
}
async function initializePoll(taskId:string,batchId:string){
 initializing.value=batchId
 try{
  await apiPost('/phase10/api-tasks/'+taskId+'/upload-batches/'+batchId+'/case-polling',{
   interval_seconds:10,max_attempts:30
  })
  ElMessage.success('已创建案件轮询检查点；未向 IDP 发起查询')
  await refresh()
 }catch(e){ElMessage.error(e instanceof Error?e.message:String(e))}
 finally{initializing.value=''}
}
async function planExports(taskId:string,batchId:string){
 exportPlanning.value=batchId
 try{
  const result=await apiPost<{total:number}>('/phase10/api-tasks/'+taskId+'/upload-batches/'+batchId+'/export-slots/plan')
  ElMessage.success('已规划 '+result.total+' 个导出槽位，未向 IDP 发起请求')
  await refresh()
 }catch(e){ElMessage.error(e instanceof Error?e.message:String(e))}
 finally{exportPlanning.value=''}
}
async function importVerified(taskId:string,batchId:string){
 importing.value=batchId
 try{
  const result=await apiPost<{bills_created:number;issues:number}>('/phase10/api-tasks/'+taskId+'/upload-batches/'+batchId+'/import-verified')
  ElMessage.success('已复用现有 API 任务入库，新增账票 '+result.bills_created+'，待核对问题 '+result.issues)
  await refresh()
 }catch(e){ElMessage.error(e instanceof Error?e.message:String(e))}
 finally{importing.value=''}
}
async function liveAction(taskId:string, action:string, path:string, message:string, confirm=false){
 liveBusy.value=taskId+':'+action
 try{
  if(confirm){
   const info=preflightRecords.value[taskId]
   if(!info)throw new Error('请先点击真实 API 预检')
   await ElMessageBox.confirm(
    '即将向 '+info.environment_code+' ('+info.endpoint_host+') 发送一批真实文件。此操作不可自动重试，确认继续？',
    '真实 IDP 上传确认',{type:'warning',confirmButtonText:'确认上传',cancelButtonText:'取消'})
  }
  const result=await apiPost<Record<string,unknown>>(path)
  ElMessage.success(message+'：'+String(result.status??result.total??'请求已处理'))
  await refresh()
 }catch(e){if(e!=='cancel')ElMessage.error(e instanceof Error?e.message:String(e))}
 finally{liveBusy.value=''}
}
async function livePreflight(taskId:string){
 liveBusy.value=taskId+':preflight'
 try{
  const info=await apiGet<{environment_code:string;endpoint_host:string;ready_to_upload:number;file_count:number}>('/phase11/api-tasks/'+taskId+'/preflight')
  preflightRecords.value[taskId]=info
  ElMessage.success('预检完成：'+info.environment_code+' · '+info.file_count+' 份文件 · '+info.ready_to_upload+' 个待上传批次')
 }catch(e){delete preflightRecords.value[taskId];ElMessage.error(e instanceof Error?e.message:String(e))}
 finally{liveBusy.value=''}
}
async function scheduleAction(taskId:string, action:'start'|'pause'){
 liveBusy.value=taskId+':schedule'
 try{
  if(action==='start'){
   await ElMessageBox.confirm('确认启动真实 IDP 自动调度？上传为非幂等操作，自动执行将按批上传并持续轮询。必须已开启后端安全开关并单独运行专用 Worker。','确认启动真实识别',{type:'warning',confirmButtonText:'启动',cancelButtonText:'取消'})
  }
  const state=await apiPost<ScheduleStatus>('/phase11/api-tasks/'+taskId+'/schedule/'+action)
  ElMessage.success('调度状态：'+state.status)
  await refresh()
 }catch(e){if(e!=='cancel')ElMessage.error(e instanceof Error?e.message:String(e))}
 finally{liveBusy.value=''}
}
function slotsFor(taskId:string,batchId:string){return exportRecords.value[taskId]?.filter(x=>x.batch_id===batchId)??[]}
function pollingFor(taskId:string,batchId:string){
 return pollRecords.value[taskId]?.find(item=>item.batch_id===batchId)
}
onMounted(()=>{void refresh()})
watch(()=>props.datasetId,()=>{
 routePreview.value=[]
 overrides.value={}
 billTypeChoices.value={}
 void refresh()
})
watch(()=>[...props.fileIds].sort().join(','),()=>{routePreview.value=[]})
</script>
<template>
 <section class="phase2-panel">
  <div class="phase2-heading"><div><span class="phase2-step">10</span><strong>API 识别任务配置</strong><small>人工维护业务场景与 Scene ID · 当前不执行真实请求</small></div><el-button size="small" @click="refresh">刷新配置</el-button></div>
  <el-alert title="Phase 10.11 支持按账票类型和默认业务场景自动路由，也可对单个文件选择其他已绑定场景。没有默认配置或文件类型未知时必须手动指定，不会调用真实 IDP。"  type="warning" :closable="false" style="margin:12px 0"/>
  <div class="phase2-form">
   <div class="phase2-field"><label>API 环境</label><el-select v-model="env" placeholder="请先配置环境" style="width:100%" @change="()=>{sceneId='';routePreview=[];overrides={}}"><el-option v-for="e in envs.filter(x=>x.enabled)" :key="e.code" :value="e.code" :label="e.name+' ('+e.code+')'"/></el-select></div>
   <div class="phase2-field"><label>业务场景（单场景模式）</label><el-select v-model="sceneId" :disabled="autoRoute" placeholder="选择场景" style="width:100%"><el-option v-for="s in availableScenes" :key="s.id" :value="s.id" :label="s.name"/></el-select></div>
   <div class="phase2-field"><label>业务场景 ID（IDP sceneId）</label><el-input :model-value="autoRoute?'以文件路由预览为准':(selectedScene?.environment_scene_ids[env]??'')" disabled/></div>
   <div class="phase2-field"><label>识别日期</label><el-input :model-value="recognitionDate" disabled/></div>
   <div class="phase2-field"><label>每批文件数</label><el-input-number v-model="batchSize" :min="1" :max="10" controls-position="right"/></div>
   <div class="phase2-field"><label>并发数（待执行阶段启用）</label><el-input-number v-model="concurrency" :min="1" :max="5" controls-position="right"/></div>
   <div class="phase2-field"><label>案件集约</label><el-switch v-model="aggregated" active-text="启用"/></div>
   <div class="phase2-field"><label>导出类型</label><el-tag>PREPROCESSED</el-tag> <el-tag>VERIFICATION_RESULTS</el-tag></div>
  </div>
  <el-checkbox v-model="autoRoute" @change="routePreview=[]">按账票类型自动匹配默认业务场景（可针对单文件切换）</el-checkbox>
  <template v-if="autoRoute">
   <el-alert title="只有存在明确账票类型与默认场景的文件才会自动匹配；未分类文件必须人工选择业务场景。" type="info" :closable="false" style="margin:10px 0"/>
   <PaginatedTable :data="scopedFiles" max-height="260" size="small" empty-text="尚未扫描文件">
    <el-table-column label="源文件" prop="relative_path" min-width="190"/>
    <el-table-column label="本次账票类型" min-width="190"><template #default="{row}">
     <el-select v-model="billTypeChoices[row.id]" clearable filterable placeholder="选择账票类型（可留空）" style="width:100%" @change="()=>{routePreview=[];delete overrides[row.id]}">
      <el-option v-for="bill in billTypes.filter(x=>x.enabled)" :key="bill.code" :value="bill.code" :label="bill.code+' / '+bill.name"/>
     </el-select>
     <small v-if="row.form" class="phase2-hint">扫描标记：{{row.form}}</small>
    </template></el-table-column>
    <el-table-column label="业务场景（空表示使用默认）" min-width="250"><template #default="{row}">
     <el-select v-model="overrides[row.id]" clearable filterable placeholder="使用默认业务场景" style="width:100%" @change="routePreview=[]">
      <el-option v-for="b in sceneChoices(effectiveBillType(row))" :key="b.id" :value="b.scene_id" :label="b.scene_name+' · '+b.remote_scene_id"/>
     </el-select>
    </template></el-table-column>
    <el-table-column label="解析场景 ID" min-width="170"><template #default="{row}">{{routeOf(row.id)?.remote_scene_id||'未解析'}}</template></el-table-column>
   </PaginatedTable>
   <el-button :loading="previewing" :disabled="!datasetId||!env||!allFileCount" @click="previewRoutes">预览文件与业务场景匹配（不上传）</el-button>
  </template>
  <p class="phase2-hint">已选文件：{{fileIds.length?fileIds.length+' 份（指定文件）':allFileCount+' 份（全部已扫描）'}}；选择模式：{{autoRoute?'按文件匹配':'手动单场景'}}。保存时会冻结文件清单、Scene ID、场景版本和文件 SHA256。</p>
  <el-button type="primary" :loading="saving" :disabled="!datasetId||!recognitionDate||(!autoRoute&&!sceneId)||!env||!allFileCount||(autoRoute&&routePreview.length!==scopedFiles.length)" @click="save">保存 API 任务配置（不上传）</el-button>
  <PaginatedTable :data="drafts.filter(d=>d.dataset_id===datasetId)" size="small" max-height="200" style="margin-top:15px" empty-text="尚无已保存任务配置">
   <el-table-column label="识别日期" prop="recognition_date" width="125"/>
   <el-table-column label="业务场景" min-width="160"><template #default="{row}">{{row.snapshot.routing_mode==='AUTO'?'逐文件自动路由':row.snapshot.scene_name}}</template></el-table-column>
   <el-table-column label="环境" min-width="85"><template #default="{row}">{{row.snapshot.environment_code}}</template></el-table-column>
   <el-table-column label="文件数量" width="90"><template #default="{row}">{{row.snapshot.file_manifest.length}}</template></el-table-column>
   <el-table-column label="状态" width="120"><template #default="{row}">{{prepared.some(p=>p.draft_id===row.id)?'已准备（未上传）':'仅草稿'}}</template></el-table-column>
   <el-table-column label="操作" width="135"><template #default="{row}"><el-button link type="primary" :loading="preparing===row.id" :disabled="prepared.some(p=>p.draft_id===row.id)" @click="prepareDraft(row)">准备 API 任务</el-button></template></el-table-column>
  </PaginatedTable>
  <div class="phase2-heading" style="margin-top:18px"><div><strong>上传批次及案件进度</strong><small>状态来自本地持久化记录，不代表实时 IDP 查询</small></div></div>
  <template v-for="plan in prepared.filter(p=>drafts.some(d=>d.dataset_id===datasetId&&d.id===p.draft_id))" :key="plan.task_id">
   <div class="phase2-selection" style="margin:10px 0">API 任务：{{plan.task_id}} · {{plan.status}} · 已入库 {{importRecords[plan.task_id]?.items_imported??0}} / {{importRecords[plan.task_id]?.items_total??0}} · 账票 {{importRecords[plan.task_id]?.bills_total??0}} · 待核对 {{importRecords[plan.task_id]?.issues_total??0}} <el-button size="small" :loading="planning===plan.task_id" :disabled="(batchRecords[plan.task_id]?.length??0)>0" @click="planBatches(plan.task_id)">生成上传批次（不上传）</el-button> <el-button size="small" plain :loading="liveBusy===plan.task_id+':preflight'" @click="livePreflight(plan.task_id)">真实 API 预检（不上传）</el-button> <span v-if="preflightRecords[plan.task_id]" class="phase2-hint">已核验：{{preflightRecords[plan.task_id]?.environment_code}} / {{preflightRecords[plan.task_id]?.endpoint_host}}</span></div>
 <div class="phase2-selection" style="margin:8px 0">
     自动调度：{{schedules[plan.task_id]?.status??'NOT_STARTED'}} · 已上传 {{schedules[plan.task_id]?.uploaded??0}} / {{schedules[plan.task_id]?.batches??0}} 批 · ZIP 已核验 {{schedules[plan.task_id]?.verified??0}} / {{schedules[plan.task_id]?.exports??0}}
     <el-button size="small" type="danger" plain :disabled="schedules[plan.task_id]?.status==='RUNNING'||schedules[plan.task_id]?.status==='COMPLETED'||schedules[plan.task_id]?.status==='BLOCKED'" @click="scheduleAction(plan.task_id,'start')">启动自动识别</el-button>
     <el-button size="small" :disabled="schedules[plan.task_id]?.status!=='RUNNING'" @click="scheduleAction(plan.task_id,'pause')">暂停新调度</el-button>
     <span v-if="schedules[plan.task_id]?.manual_reconciliation" class="phase2-hint">需要人工核对，不会自动重传</span>
   </div>
   <PaginatedTable :data="batchRecords[plan.task_id]??[]" border size="small" max-height="220" empty-text="尚未分配上传批次">
    <el-table-column label="批次 ID" prop="id" min-width="220"/>
    <el-table-column label="源文件数" prop="file_count" width="90"/>
    <el-table-column label="业务场景 ID (sceneId)" prop="scene_id" min-width="165"/>
    <el-table-column label="上传状态" prop="status" width="145"/>
    <el-table-column label="IDP batchNo" min-width="160"><template #default="{row}">{{row.batch_no||'未上传'}}</template></el-table-column>
    <el-table-column label="案件进度" min-width="175"><template #default="{row}">
     <template v-if="pollingFor(plan.task_id,row.id)"><span>{{pollingFor(plan.task_id,row.id)?.completed_cases}} / {{pollingFor(plan.task_id,row.id)?.total_cases}}</span> · {{pollingFor(plan.task_id,row.id)?.status}}</template>
     <span v-else>未初始化</span>
    </template></el-table-column>
    <el-table-column label="集约状态" min-width="130"><template #default="{row}">{{pollingFor(plan.task_id,row.id)?.aggregation_status||'—'}}</template></el-table-column>
    <el-table-column label="操作" min-width="410"><template #default="{row}">
     <el-button size="small" type="danger" plain :loading="liveBusy===plan.task_id+':upload:'+row.id" :disabled="row.status!=='INTENT'||!preflightRecords[plan.task_id]" @click="liveAction(plan.task_id,'upload:'+row.id,'/phase11/api-tasks/'+plan.task_id+'/batches/'+row.id+'/upload','真实上传',true)">真实上传</el-button>
     <el-button link :loading="initializing===row.id" :disabled="row.status!=='UPLOADED'||!!pollingFor(plan.task_id,row.id)" @click="initializePoll(plan.task_id,row.id)">初始化</el-button>
     <el-button size="small" plain :loading="liveBusy===plan.task_id+':poll:'+row.id" :disabled="row.status!=='UPLOADED'||['READY_FOR_EXPORT','NEEDS_REVIEW','TIMED_OUT'].includes(pollingFor(plan.task_id,row.id)?.status??'')" @click="liveAction(plan.task_id,'poll:'+row.id,'/phase11/api-tasks/'+plan.task_id+'/batches/'+row.id+'/poll','案件轮询')">查询案件</el-button>
     <el-button link :loading="exportPlanning===row.id" :disabled="pollingFor(plan.task_id,row.id)?.status!=='READY_FOR_EXPORT'||slotsFor(plan.task_id,row.id).length>0" @click="planExports(plan.task_id,row.id)">离线规划</el-button>
     <el-button size="small" plain :loading="liveBusy===plan.task_id+':exports:'+row.id" :disabled="pollingFor(plan.task_id,row.id)?.status!=='READY_FOR_EXPORT'||slotsFor(plan.task_id,row.id).length>0" @click="liveAction(plan.task_id,'exports:'+row.id,'/phase11/api-tasks/'+plan.task_id+'/batches/'+row.id+'/prepare-exports','规划双类型导出')">规划导出</el-button>
     <el-button link :loading="importing===row.id" :disabled="slotsFor(plan.task_id,row.id).length===0||!slotsFor(plan.task_id,row.id).every(s=>s.status==='VERIFIED')" @click="importVerified(plan.task_id,row.id)">离线导入</el-button>
     <el-button size="small" plain :loading="liveBusy===plan.task_id+':import:'+row.id" :disabled="slotsFor(plan.task_id,row.id).length===0||!slotsFor(plan.task_id,row.id).every(s=>s.status==='VERIFIED')" @click="liveAction(plan.task_id,'import:'+row.id,'/phase11/api-tasks/'+plan.task_id+'/batches/'+row.id+'/import','入库')">导入账票</el-button>
    </template></el-table-column>
   </PaginatedTable>
   <PaginatedTable :data="exportRecords[plan.task_id]??[]" size="small" max-height="220" empty-text="尚未规划导出槽位；需先完成批次轮询">
    <el-table-column label="案件号" prop="case_no" min-width="145"/>
    <el-table-column label="导出类型" prop="content_type" min-width="180"/>
    <el-table-column label="状态" prop="status" width="130"/>
    <el-table-column label="本地 ZIP" min-width="240"><template #default="{row}">{{row.zip_path||'尚未下载'}}</template></el-table-column>
    <el-table-column label="真实执行" width="125"><template #default="{row}">
     <el-button size="small" plain :loading="liveBusy===plan.task_id+':export:'+row.id" :disabled="row.status!=='PLANNED'" @click="liveAction(plan.task_id,'export:'+row.id,'/phase11/api-tasks/'+plan.task_id+'/exports/'+row.id+'/execute','真实导出与 ZIP 下载')">发起导出</el-button>
    </template></el-table-column>
   </PaginatedTable>
   <div v-for="progress in pollRecords[plan.task_id]??[]" :key="progress.batch_id">
    <template v-if="progress.total_cases||progress.last_error_code">
     <p class="phase2-hint">批次 {{progress.batch_no||progress.batch_id}} · 查询 {{progress.attempts}} / {{progress.max_attempts}} 次 · {{progress.status}} <template v-if="progress.last_error_code">· 异常代码 {{progress.last_error_code}}</template></p>
     <PaginatedTable :data="progress.cases" size="small" max-height="180" empty-text="尚无已取得案件">
      <el-table-column prop="case_no" label="案件号" min-width="150"/>
      <el-table-column prop="case_status" label="案件状态" min-width="140"/>
     </PaginatedTable>
    </template>
   </div>
  </template>
 </section>
</template>
