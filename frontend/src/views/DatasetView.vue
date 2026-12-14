<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { apiGet, apiPost } from '../api/client'
import { ElMessage } from 'element-plus'
import ListPagination from '../components/ListPagination.vue'
import PaginatedTable from '../components/PaginatedTable.vue'
type Dataset={id:string;name:string;source_root:string;source_kind?:string}
type FileRow={id:string;relative_path:string;size:number}
type Task={task_id:string;dataset_id:string;recognition_date:string;status:string;mode:string}
type Version={recognition_date:string;bill_count:number;annotated:number;unannotated:number;not_required:number;ready_bills:number;exceptions:number;report_count:number}
type Overview={source_files:number;task_count:number;versions:Version[];report_scope_note:string}
type DatasetReport={run_id:string;recognition_date:string;status:string;rule_version:string;created_at:string;bill_count:number}
const reports=ref<DatasetReport[]>([]),reportBusy=ref(false),reportError=ref('')
const datasets=ref<Dataset[]>([]), selected=ref(''), files=ref<FileRow[]>([]), tasks=ref<Task[]>([])
const overview=ref<Overview|null>(null), selectedDate=ref('')
const versions=computed(()=>overview.value?.versions??[])
const selectedVersion=computed(()=>versions.value.find(v=>v.recognition_date===selectedDate.value)??null)
const filteredTasks=computed(()=>recent.value.filter(t=>!selectedDate.value||t.recognition_date===selectedDate.value))
const metrics=computed(()=>[{label:'源文件',value:overview.value?.source_files??files.value.length},{label:'识别任务',value:overview.value?.task_count??recent.value.length},{label:'账票数',value:selectedVersion.value?.bill_count??'—'},{label:'已标注',value:selectedVersion.value?.annotated??'—'},{label:'待处理异常',value:selectedVersion.value?.exceptions??'—'},{label:'关联报告',value:selectedVersion.value?.report_count??'—'}])
async function loadOverview(){if(!selected.value){overview.value=null;return}const id=selected.value;const data=await apiGet<Overview>('/datasets/'+id+'/overview');if(selected.value===id){overview.value=data;if(!data.versions.some(v=>v.recognition_date===selectedDate.value))selectedDate.value=data.versions[0]?.recognition_date??''}}

const busy=ref(false), error=ref(''), dialog=ref(false), name=ref(''), folder=ref(''), folderKind=ref<'LOCAL_DIRECTORY'|'LOCAL_STAGING'|'CUSTOMER_X'>('LOCAL_DIRECTORY'), picking=ref(false)
async function openNativePicker(){picking.value=true;error.value='';try{const result=await apiPost<{path:string|null;cancelled:boolean;source_kind:string}>('/datasets/pick-local-folder'+(folderKind.value==='CUSTOMER_X'?'?allow_customer=true':''));if(result.path){folder.value=result.path;folderKind.value=result.source_kind==='CUSTOMER_X'?'CUSTOMER_X':'LOCAL_DIRECTORY'}}catch(e){error.value=e instanceof Error?e.message:String(e)}finally{picking.value=false}}
type BrowseEntry={name:string;path:string;size?:number}
type BrowseResponse={path:string;directories:BrowseEntry[];files:BrowseEntry[]}
const picker=ref(false), browsing=ref(false), browseError=ref(''), browsePath=ref('')
const browserData=ref<BrowseResponse>({path:'',directories:[],files:[]})
type ScanResult={total:number;new:number;unchanged:number;skipped?:number;skipped_reasons?:Record<string,number>;errors?:number}
const scanResult=ref<ScanResult|null>(null)
const normalizeFolder=(v:string)=>v.trim().replace(/\\/g,'/').replace(/\/$/,'').toLowerCase()
const duplicateFolder=computed(()=>datasets.value.some(d=>(d.source_kind??'LOCAL_STAGING')===folderKind.value&&normalizeFolder(d.source_root)===normalizeFolder(folder.value)))
const parentPath=computed(()=>browsePath.value.split('/').slice(0,-1).join('/'))
async function openDirectory(path:string){
  browsing.value=true; browseError.value=''
  try{
    const response=await apiGet<BrowseResponse>('/datasets/browse?path='+encodeURIComponent(path))
    browsePath.value=response.path;browserData.value=response
  }catch(e){browseError.value=e instanceof Error?e.message:String(e)}
  finally{browsing.value=false}
}
function openPicker(){picker.value=true;void openDirectory('')}
function selectDirectory(){if(!browsePath.value)return;folder.value=browsePath.value;folderKind.value='LOCAL_STAGING';picker.value=false}

const search=ref(''), fileSearch=ref(''), directory=ref(''), tab=ref('files')
const filePage=ref(1), filePageSize=10
const datasetPage=ref(1)
const pagedDatasets=computed(()=>visibleDatasets.value.slice((datasetPage.value-1)*10,datasetPage.value*10))
const visibleDatasets=computed(()=>datasets.value.filter(d=>(d.name+' '+d.source_root).toLowerCase().includes((search.value??'').toLowerCase())))
const visibleFiles=computed(()=>files.value.filter(f=>(!directory.value||f.relative_path.startsWith(directory.value+'/'))&&f.relative_path.toLowerCase().includes((fileSearch.value??'').toLowerCase())))
const pagedFiles=computed(()=>visibleFiles.value.slice((filePage.value-1)*filePageSize,(filePage.value)*filePageSize))
watch([fileSearch,directory,selected],()=>{filePage.value=1})
watch(search,()=>{datasetPage.value=1})
watch(visibleDatasets,()=>{datasetPage.value=Math.min(datasetPage.value,Math.max(1,Math.ceil(visibleDatasets.value.length/10)))})
watch(visibleFiles,()=>{filePage.value=Math.min(filePage.value,Math.max(1,Math.ceil(visibleFiles.value.length/filePageSize)))})
const current=computed(()=>datasets.value.find(d=>d.id===selected.value))
const labels:Record<string,string>={LOCAL_EXPORT_IMPORT:'本地导出导入',EXPORTS_IMPORTED:'已导入结果',COMPLETED:'已完成',FAILED:'失败',RUNNING:'执行中',PENDING:'待执行',MOCK:'模拟识别'}
const display=(v:string)=>labels[v]??v
const formatSize=(n:number)=>n<1024?n+' B':n<1048576?(n/1024).toFixed(1)+' KB':(n/1048576).toFixed(1)+' MB'
const directories=computed(()=>{const roots:{label:string;path:string;children:any[]}[]=[];for(const f of files.value){let nodes=roots;let path='';for(const label of f.relative_path.split('/').slice(0,-1)){path+=(path?'/':'')+label;let n=nodes.find(x=>x.path===path);if(!n){n={label,path,children:[]};nodes.push(n)}nodes=n.children}}return [{label:'全部文件',path:'',children:roots}]})

const recent=computed(()=>tasks.value.filter(t=>t.dataset_id===selected.value))
async function run(fn:()=>Promise<void>){busy.value=true;error.value='';try{await fn()}catch(e){error.value=e instanceof Error?e.message:String(e)}finally{busy.value=false}}
async function loadFiles(){files.value=[];if(!selected.value)return;const id=selected.value;const all:FileRow[]=[];for(let page=1;;page++){const r=await apiGet<{items:FileRow[];total:number}>('/datasets/'+id+'/files?page='+page+'&page_size=200');all.push(...r.items);if(all.length>=r.total||!r.items.length)break}if(selected.value===id)files.value=all}
async function refresh(){const [d,t]=await Promise.all([apiGet<{items:Dataset[]}>('/datasets'),apiGet<{items:Task[]}>('/recognition/tasks')]);datasets.value=d.items;tasks.value=t.items;if(!datasets.value.some(x=>x.id===selected.value))selected.value=d.items[0]?.id??'';await Promise.all([loadFiles(),loadOverview()])}
function choose(id:string){if(busy.value)return;directory.value='';fileSearch.value='';scanResult.value=null;overview.value=null;selectedDate.value='';selected.value=id;void run(async()=>{await Promise.all([loadFiles(),loadOverview()])})}
function create(){if(duplicateFolder.value){error.value='该目录已登记为测试集，请选择其他目录';return}void run(async()=>{const d=await apiPost<Dataset>('/datasets',{name:name.value.trim(),source_root:folder.value.trim(),source_kind:folderKind.value});selected.value=d.id;dialog.value=false;name.value='';folder.value='';folderKind.value='LOCAL_DIRECTORY';scanResult.value=null;await refresh()})}
function scan(){void run(async()=>{const result=await apiPost<ScanResult>('/datasets/'+selected.value+'/scan');scanResult.value=result;await Promise.all([loadFiles(),loadOverview()]);ElMessage.success(`扫描完成：共 ${result.total} 个，新登记 ${result.new} 个，未变化 ${result.unchanged} 个`)})}
async function loadReports(){
  if(!selected.value){reports.value=[];return}
  const datasetId=selected.value,day=selectedDate.value
  reportBusy.value=true;reportError.value=''
  try{
    const result=await apiGet<{items:DatasetReport[]}>('/datasets/'+datasetId+'/reports'+(day?'?recognition_date='+encodeURIComponent(day):''))
    if(datasetId===selected.value&&day===selectedDate.value)reports.value=result.items
  }catch(e){reportError.value=e instanceof Error?e.message:String(e)}
  finally{reportBusy.value=false}
}
function openReport(id:string,view:'overview'|'fields'|'tables'|'legacy'='overview'){window.open('/api/v1/reports/'+encodeURIComponent(id)+'/html?view='+view,'_blank','noopener')}
watch([tab,selectedDate,selected],()=>{if(tab.value==='reports')void loadReports()})
onMounted(()=>void run(refresh))
</script>
<template>
<section class="page-heading"><div><h1>测试集管理</h1><p>统一管理本地测试集、源文件及识别任务</p></div><el-button type="primary" @click="dialog=true">新增测试集</el-button></section>
<el-alert v-if="error" :title="error" type="error" :closable="false"/>
<div class="dataset-layout" v-loading="busy">
<section class="panel dataset-sidebar"><strong>测试集列表（{{datasets.length}}）</strong><el-input v-model="search" clearable placeholder="搜索测试集" size="small"/>
<button v-for="d in pagedDatasets" :key="d.id" class="dataset-item" :class="{active:d.id===selected}" @click="choose(d.id)"><strong :title="d.name">{{d.name}}</strong><small :title="d.source_root">{{d.source_root}}</small></button><ListPagination :page="datasetPage" :total="visibleDatasets.length" @change="next=>datasetPage=next"/><el-empty v-if="!visibleDatasets.length" description="暂无匹配测试集"/></section>
<section class="panel dataset-detail" v-if="current"><div class="dataset-heading"><div class="heading-text"><h2 :title="current.name">{{current.name}}</h2><small>{{current.source_kind==='LOCAL_DIRECTORY'||current.source_kind==='CUSTOMER_X'?current.source_root:'workspace/staging/source_files/'+current.source_root}}</small></div><el-button @click="run(refresh)">刷新</el-button><el-button :disabled="busy" @click="scan">扫描文件</el-button></div>
<el-alert v-if="scanResult" type="success" :closable="true" @close="scanResult=null" :title="`扫描结果：有效 ${scanResult.total}，新增 ${scanResult.new}，未变化 ${scanResult.unchanged}，跳过 ${scanResult.skipped ?? 0}（不支持的扩展名），错误 ${scanResult.errors ?? 0}。安全异常会使扫描整体失败且不提交。`" class="scan-notice"/>
<div class="version-filter"><strong>识别日期版本</strong><el-select v-model="selectedDate" placeholder="暂无识别日期" clearable style="width:170px"><el-option v-for="v in versions" :key="v.recognition_date" :label="v.recognition_date" :value="v.recognition_date"/></el-select><span class="dataset-hint">日期仅筛选账票与识别记录；源文件与任务总数为测试集整体数据</span></div>
<div class="dataset-metrics"><div v-for="m in metrics" :key="m.label">{{m.label}}<strong>{{m.value}}</strong></div></div>
<div class="dataset-actions"><router-link :to="{path:'/recognition',query:{dataset_id:selected,recognition_date:selectedDate}}"><el-button type="primary">1. 识别任务</el-button></router-link><span>›</span><router-link :to="{path:'/annotation',query:{dataset_id:selected,recognition_date:selectedDate}}"><el-button>2. 标准答案</el-button></router-link><span>›</span><router-link :to="{path:'/evaluation',query:{dataset_id:selected,recognition_date:selectedDate}}"><el-button>3. 精度评测</el-button></router-link></div>
<p class="dataset-hint">按选定日期进入标注与评测；报告包含明确关联本测试集的全部或部分账票快照，跨测试集和无归属的整日评测不计入。</p>
<el-tabs v-model="tab"><el-tab-pane :label="'源文件（'+files.length+'）'" name="files"><div class="file-layout"><aside><h3>目录结构</h3><el-tree :data="directories" node-key="path" highlight-current default-expand-all @node-click="directory=$event.path"/></aside><div class="file-main"><div class="file-toolbar"><strong>{{directory||'全部文件'}}（{{visibleFiles.length}}）</strong><el-input v-model="fileSearch" clearable size="small" placeholder="搜索文件"/></div><el-table :data="pagedFiles" size="small" max-height="420" empty-text="暂无文件"><el-table-column label="文件名称" min-width="180" show-overflow-tooltip><template #default="{row}">{{row.relative_path.split('/').pop()}}</template></el-table-column><el-table-column prop="relative_path" label="相对路径" min-width="200" show-overflow-tooltip/><el-table-column label="大小" width="100"><template #default="{row}">{{formatSize(row.size)}}</template></el-table-column></el-table><ListPagination class="file-pagination" :page="filePage" :total="visibleFiles.length" @change="next=>filePage=next"/></div></div></el-tab-pane>
<el-tab-pane :label="'识别记录（'+filteredTasks.length+'）'" name="tasks"><PaginatedTable :data="filteredTasks" :reset-key="selected + selectedDate" size="small" empty-text="暂无任务"><el-table-column prop="recognition_date" label="识别日期" width="130"/><el-table-column label="模式"><template #default="{row}">{{display(row.mode)}}</template></el-table-column><el-table-column label="状态"><template #default="{row}"><el-tag size="small" type="info">{{display(row.status)}}</el-tag></template></el-table-column><el-table-column prop="task_id" label="任务编号" show-overflow-tooltip/><el-table-column label="操作" width="110"><template #default="{row}"><router-link :to="{path:'/recognition',query:{dataset_id:selected,recognition_date:row.recognition_date,task_id:row.task_id}}">查看任务详情</router-link></template></el-table-column></PaginatedTable></el-tab-pane><el-tab-pane :label="'评测报告（'+(selectedVersion?.report_count??0)+'）'" name="reports"><el-alert v-if="reportError" :title="reportError" type="error" :closable="false"/><p class="dataset-hint">显示明确关联当前测试集与识别日期的评测报告（包括整份测试集评测）；跨测试集及无明确测试集归属的整日报告不计入。</p><PaginatedTable :data="reports" :reset-key="selected + selectedDate" v-loading="reportBusy" size="small" empty-text="当前范围没有可归属的评测报告"><el-table-column prop="recognition_date" label="识别日期" width="130"/><el-table-column label="报告编号" prop="run_id" min-width="180" show-overflow-tooltip/><el-table-column prop="bill_count" label="账票数" width="85"/><el-table-column prop="status" label="状态" width="110"/><el-table-column label="操作" width="285"><template #default="{row}"><el-button link type="primary" @click="openReport(row.run_id, 'overview')">精度总览</el-button><el-button link type="primary" @click="openReport(row.run_id, 'fields')">文本字段</el-button><el-button link type="primary" @click="openReport(row.run_id, 'tables')">表格字段</el-button></template></el-table-column></PaginatedTable><router-link to="/reports"><el-button link>查看全部历史报告</el-button></router-link></el-tab-pane></el-tabs>
</section><section v-else class="panel"><el-empty description="请选择或新增测试集"/></section></div>
<el-dialog v-model="dialog" title="新增测试集" width="560px"><el-form label-position="top"><el-form-item label="测试集名称"><el-input v-model="name"/></el-form-item><el-form-item label="数据源"><el-radio-group v-model="folderKind" @change="folder=''"><el-radio value="LOCAL_DIRECTORY">本机电脑目录</el-radio><el-radio value="CUSTOMER_X">客户 X 盘（需授权且 21:00 前）</el-radio><el-radio value="LOCAL_STAGING">平台暂存目录（兼容旧数据）</el-radio></el-radio-group></el-form-item><el-form-item label="源文件目录"><div class="folder-control"><el-input v-model="folder" :placeholder="folderKind==='CUSTOMER_X'?'例如 X:\\授权目录':folderKind==='LOCAL_DIRECTORY'?'例如 D:\\IDP测试集\\HG02-001':'例如 demo'"/><el-button v-if="folderKind!=='LOCAL_STAGING'" data-testid="native-folder-picker" :loading="picking" @click="openNativePicker">选择目录</el-button><el-button v-else data-testid="browse-folders" @click="openPicker">浏览暂存目录</el-button></div><small v-if="duplicateFolder" class="folder-warning">该目录已登记为测试集</small></el-form-item></el-form><p class="dataset-hint">{{folderKind==='CUSTOMER_X'?'客户 X 盘默认禁用；需明确授权，且只能在客户时区 21:00 前浏览和扫描，所有源文件只读。':folderKind==='LOCAL_DIRECTORY'?'调用 Windows 原生目录窗口，支持本地多个磁盘；其他网络盘禁止作为数据源。':'仅浏览 workspace/staging/source_files 下的子目录。'}}</p><template #footer><el-button @click="dialog=false">取消</el-button><el-button type="primary" :loading="busy" :disabled="!name.trim()||!folder.trim()||duplicateFolder||picking" @click="create">登记</el-button></template></el-dialog>
<el-dialog v-model="picker" title="选择本地暂存目录" width="560px" append-to-body>
  <p class="dataset-hint">只允许浏览 workspace/staging/source_files 下的本地文件夹，不读取文件内容。</p>
  <div class="browse-toolbar">
    <el-button size="small" :disabled="browsing||!browsePath" @click="openDirectory(parentPath)">上一级</el-button>
    <span class="browse-current" :title="browsePath||'根目录'">{{browsePath||'根目录'}}</span>
  </div>
  <el-alert v-if="browseError" type="error" :closable="false" :title="browseError"/>
  <div class="browse-list" v-loading="browsing">
    <button v-for="d in browserData.directories" :key="d.path" type="button" class="browse-folder" @click="openDirectory(d.path)">📁 {{d.name}}</button>
    <p v-if="!browserData.directories.length" class="dataset-hint">当前目录没有子文件夹</p>
  </div>
  <h4>当前目录支持的文件（{{browserData.files.length}}）</h4>
  <PaginatedTable :data="browserData.files" height="160" size="small" empty-text="当前目录暂无支持的文件">
    <el-table-column prop="name" label="文件名" show-overflow-tooltip/>
    <el-table-column label="大小" width="100"><template #default="{row}">{{formatSize(row.size??0)}}</template></el-table-column>
  </PaginatedTable>
  <template #footer><el-button @click="picker=false">取消</el-button><el-button type="primary" :disabled="!browsePath||browsing||!!browseError" @click="selectDirectory">选择此目录</el-button></template>
</el-dialog>
</template>
<style scoped>
.dataset-layout{display:grid;grid-template-columns:260px minmax(0,1fr);gap:12px;align-items:start}.dataset-layout>.panel{min-width:0}.dataset-sidebar{display:flex;flex-direction:column;gap:8px}.dataset-item{display:block;width:100%;min-width:0;text-align:left;padding:10px;border:1px solid #e5e7eb;border-radius:5px;background:white;cursor:pointer;color:inherit}.dataset-item.active{background:#eff6ff;border-color:#93b4fa}.dataset-item strong,.dataset-item small{display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.heading-text h2{display:block;overflow-wrap:anywhere}.dataset-item small,.dataset-heading small{display:block;color:#64748b;margin-top:5px}.dataset-heading small{overflow-wrap:anywhere}.dataset-heading{display:flex;align-items:center;gap:8px}.heading-text{flex:1;min-width:0}.dataset-heading h2{font-size:17px;margin:0} .dataset-metrics{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:8px;margin:14px 0}.dataset-metrics>div{border:1px solid #e5e7eb;border-radius:5px;padding:10px;font-size:12px;color:#64748b}.dataset-metrics strong{display:block;font-size:22px;color:#334155}.dataset-metrics .unavailable{font-size:13px;color:#94a3b8;margin-top:6px}.dataset-actions{display:flex;gap:8px;align-items:center;flex-wrap:wrap}.dataset-hint{font-size:12px;color:#64748b}.file-layout{display:grid;grid-template-columns:190px minmax(0,1fr);border:1px solid #e5e7eb;border-radius:5px;min-height:220px}.file-layout aside{padding:10px;min-height:200px;border-right:1px solid #e5e7eb;overflow:auto}.file-layout h3{font-size:13px;margin:0 0 10px}.file-main{min-width:0;padding:10px}.file-pagination{display:flex;justify-content:flex-end;margin-top:12px}.file-toolbar{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:10px}.file-toolbar .el-input{width:200px}@media(max-width:1000px){.dataset-layout{grid-template-columns:1fr}.dataset-metrics{grid-template-columns:repeat(3,minmax(0,1fr))}}
.dataset-sidebar{position:sticky;top:68px;max-height:calc(100vh - 86px);overflow:auto}.dataset-item:focus-visible,.browse-folder:focus-visible{outline:2px solid #2563eb;outline-offset:2px}.version-filter{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-top:14px}.version-filter strong{font-size:13px}.folder-control{display:flex;gap:8px;width:100%}.folder-control .el-input{flex:1}.folder-warning{display:block;color:#b45309}.scan-notice{margin-top:12px}.browse-toolbar{display:flex;align-items:center;gap:10px;margin-bottom:10px}.browse-current{font-size:13px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.browse-list{border:1px solid #e5e7eb;border-radius:5px;padding:8px;min-height:100px;max-height:200px;overflow:auto}.browse-folder{display:block;border:0;text-align:left;background:transparent;padding:8px;width:100%;cursor:pointer;border-radius:4px}.browse-folder:hover{background:#eff6ff}

@media(max-width:1000px){.dataset-sidebar{position:static;max-height:330px}.file-layout{grid-template-columns:150px minmax(0,1fr)}}
@media(max-width:640px){.file-layout{grid-template-columns:minmax(0,1fr)}.file-layout aside{max-height:140px;border-right:0;border-bottom:1px solid #e2e8f0}.dataset-metrics{grid-template-columns:repeat(2,minmax(0,1fr))}.dataset-heading{flex-wrap:wrap}.dataset-actions{gap:4px}}
</style>