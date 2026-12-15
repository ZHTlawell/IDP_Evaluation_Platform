<script setup lang="ts">
import { onMounted, reactive, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'
import { apiGet } from '../../api/client'
import ListPagination from '../../components/ListPagination.vue'

type AuditEvent = {
 timestamp:string;level:string;module:string;event:string;process_id?:number;
 trace_id?:string;task_id?:string;batch_id?:string;slot_id?:string;
 bill_id?:string;run_id?:string;dataset_id?:string;
 exception_type?:string;source?:string;line_number?:number;
 stack?:Array<{source:string;line:number;function:string}>;
 stage?:string;operation?:string;status?:string;error_code?:string;
 http_status?:number;duration_ms?:number;file_count?:number
}
type LogResult = {items:AuditEvent[];total:number;page:number;page_size:number;truncated:boolean}
const route=useRoute()
const criteria=reactive({module:'',level:'',task_id:typeof route.query.task_id==='string'?route.query.task_id:'',
 batch_id:'',trace_id:'',bill_id:'',run_id:'',dataset_id:'',error_code:'',operation:''})
const range=ref<[Date,Date]|null>(null)
const items=ref<AuditEvent[]>([])
const total=ref(0)
const truncated=ref(false)
const page=ref(1)
const loading=ref(false)
let currentLoad=0
const modules=[
 {value:'application',label:'平台运行'},{value:'api',label:'本地 API'},
 {value:'idp_api',label:'IDP 外部请求'},{value:'task',label:'任务调度'},
 {value:'worker',label:'Worker'},{value:'data_source',label:'数据源'},
 {value:'annotation',label:'标准答案'},{value:'evaluation',label:'精度评测'},
 {value:'report',label:'历史报告'},{value:'error',label:'异常汇总'}
]
const moduleLabel=(value:string)=>modules.find(m=>m.value===value)?.label??value
function query(exportFile=false):string{
 const q=new URLSearchParams()
 for(const [k,v] of Object.entries(criteria)) if(v.trim())q.set(k,v.trim())
 if(range.value?.[0])q.set('since',range.value[0].toISOString())
 if(range.value?.[1])q.set('until',range.value[1].toISOString())
 if(!exportFile){q.set('page',String(page.value));q.set('page_size','10')}
 return q.toString()
}
async function load(){
 const seq=++currentLoad
 loading.value=true
 try{
  const result=await apiGet<LogResult>('/system/logs?'+query())
  if(seq!==currentLoad)return
  items.value=result.items
  total.value=result.total
  truncated.value=result.truncated
 }catch(err){
  if(seq===currentLoad){
   items.value=[];total.value=0
   ElMessage.error(err instanceof Error?err.message:String(err))
  }
 }finally{if(seq===currentLoad)loading.value=false}
}
function search(){page.value=1;void load()}
function reset(){
 criteria.module='';criteria.level='';criteria.task_id='';criteria.batch_id='';criteria.trace_id=''
 criteria.bill_id='';criteria.run_id='';criteria.dataset_id='';criteria.error_code='';criteria.operation=''
 range.value=null;search()
}
function download(){
 const link=document.createElement('a')
 link.href='/api/v1/system/logs/export?'+query(true)
 link.download='platform-events.csv'
 document.body.appendChild(link);link.click();link.remove()
}
function goto(next:number){page.value=next;void load()}
watch(()=>route.query.task_id,value=>{
 criteria.task_id=typeof value==='string'?value:'';search()
})
onMounted(()=>{void load()})
</script>
<template>
 <section class="system-logs" data-testid="system-logs-view">
  <div class="logs-head">
   <div><h2>运行日志</h2><p>按模块查询 API、任务、Worker 和业务事件；仅展示脱敏的本地结构化日志。</p></div>
   <div class="logs-actions"><el-button @click="load">刷新</el-button><el-button @click="download">导出脱敏 CSV</el-button></div>
  </div>
  <el-alert type="info" :closable="false" title="日志不包含 API Key、客户文件内容、原始异常文本和签名下载地址。未知上传或导出必须人工核对远端，不会自动重试。" class="logs-note"/>
  <div class="logs-filters">
   <el-select v-model="criteria.module" clearable placeholder="全部模块" style="width:160px" @change="search">
    <el-option v-for="m in modules" :key="m.value" :label="m.label" :value="m.value"/>
   </el-select>
   <el-select v-model="criteria.level" clearable placeholder="全部级别" style="width:125px" @change="search">
    <el-option v-for="l in ['DEBUG','INFO','WARNING','ERROR','CRITICAL']" :key="l" :value="l" :label="l"/>
   </el-select>
   <el-input v-model="criteria.task_id" clearable placeholder="任务 ID" style="width:220px" @keyup.enter="search"/>
   <el-input v-model="criteria.batch_id" clearable placeholder="批次 ID" style="width:220px" @keyup.enter="search"/>
   <el-input v-model="criteria.trace_id" clearable placeholder="Trace ID" style="width:220px" @keyup.enter="search"/>
   <el-input v-model="criteria.run_id" clearable placeholder="评测报告 ID" style="width:200px" @keyup.enter="search"/>
   <el-input v-model="criteria.bill_id" clearable placeholder="账票 ID" style="width:200px" @keyup.enter="search"/>
   <el-input v-model="criteria.error_code" clearable placeholder="异常代码，如 SSL_ERROR" style="width:200px" @keyup.enter="search"/>
   <el-input v-model="criteria.operation" clearable placeholder="接口操作名" style="width:180px" @keyup.enter="search"/>
   <el-date-picker v-model="range" type="datetimerange" range-separator="至"
    start-placeholder="开始时间" end-placeholder="结束时间" style="width:360px"/>
   <el-button type="primary" @click="search">查询</el-button><el-button @click="reset">重置</el-button>
  </div>
  <el-alert v-if="truncated" type="warning" :closable="false"
   title="日志查询有安全读取上限；较早事件可能未纳入当前结果，请缩小时间范围或使用已持久化的任务历史。"
   style="margin-bottom:12px"/>
  <el-table v-loading="loading" :data="items" border stripe size="small" empty-text="暂无符合条件的日志事件" class="logs-table">
   <el-table-column type="expand" width="40">
    <template #default="{row}">
     <div v-if="row.stack?.length" class="stack-detail">
      <strong>脱敏调用位置（仅平台源码，不包含异常原文）</strong>
      <pre v-for="(frame,i) in row.stack" :key="i">{{frame.source}}:{{frame.line}} · {{frame.function}}</pre>
     </div>
     <span v-else class="stack-detail">该事件无安全堆栈信息。</span>
    </template>
   </el-table-column>
   <el-table-column prop="timestamp" label="时间 (UTC)" min-width="205"/>
   <el-table-column prop="process_id" label="进程 PID" width="100"/>
   <el-table-column label="级别" width="95">
    <template #default="{row}"><el-tag size="small" :type="row.level==='ERROR'||row.level==='CRITICAL'?'danger':row.level==='WARNING'?'warning':'info'">{{row.level}}</el-tag></template>
   </el-table-column>
   <el-table-column label="模块" min-width="110"><template #default="{row}">{{moduleLabel(row.module)}}</template></el-table-column>
   <el-table-column prop="event" label="事件" min-width="175" show-overflow-tooltip/>
   <el-table-column prop="stage" label="环节" min-width="85"/>
   <el-table-column prop="operation" label="接口操作" min-width="160"/>
   <el-table-column prop="status" label="状态" min-width="120"/>
   <el-table-column prop="error_code" label="错误码" min-width="150"/>
   <el-table-column prop="exception_type" label="异常类型" min-width="140"/>
   <el-table-column prop="task_id" label="任务 ID" min-width="185" show-overflow-tooltip/>
   <el-table-column prop="batch_id" label="批次 ID" min-width="185" show-overflow-tooltip/>
   <el-table-column prop="bill_id" label="账票 ID" min-width="185" show-overflow-tooltip/>
   <el-table-column prop="run_id" label="评测报告 ID" min-width="185" show-overflow-tooltip/>
   <el-table-column prop="trace_id" label="Trace ID" min-width="185" show-overflow-tooltip/>
   <el-table-column prop="duration_ms" label="耗时(ms)" width="110"/>
   <el-table-column prop="http_status" label="HTTP" width="80"/>
  </el-table>
  <ListPagination :page="page" :total="total" :page-size="10" @change="goto"/>
 </section>
</template>
<style scoped>
.system-logs{display:flex;flex-direction:column;gap:16px;min-width:0}
.logs-head{display:flex;align-items:center;justify-content:space-between;gap:16px;flex-wrap:wrap}
.logs-head h2{font-size:17px;margin:0;color:var(--el-text-color-primary)}
.logs-head p{font-size:12px;color:var(--el-text-color-secondary);margin:6px 0 0}
.logs-actions,.logs-filters{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.logs-filters{padding:12px;border:1px solid var(--el-border-color-light);border-radius:8px}
.logs-table{width:100%}
.stack-detail{padding:8px 16px;color:var(--el-text-color-secondary);font-size:12px}
.stack-detail pre{white-space:pre-wrap;word-break:break-all;margin:7px 0}
@media(max-width:680px){.logs-head{align-items:flex-start}.logs-filters>*{max-width:100%}}
</style>
