<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { RouterLink } from 'vue-router'
import { apiGet } from '../../api/client'
import AppIcon from '../../components/AppIcon.vue'

type Counts = {total:number;annotated:number;unannotated:number;not_required:number;exceptions:number}
type Report = {run_id:string;recognition_date:string;created_at:string;rule_version:string;summary:{metrics:{valid_accuracy:number|null};evaluated_bills:number;excluded_bills:number}}
type IssueCounts = {total:number;open:number;confirmed:number;in_progress:number;resolved:number}
const datasets=ref<number|null>(null)
const bills=ref<Counts|null>(null)
const reportCount=ref<number|null>(null)
const latest=ref<Report[]>([])
const issues=ref<IssueCounts|null>(null)
const loading=ref(false)
const errors=ref<string[]>([])
const completion=computed(()=>bills.value && bills.value.annotated+bills.value.unannotated ? Math.round(100*bills.value.annotated/(bills.value.annotated+bills.value.unannotated)):0)
function percent(n:number|null|undefined){return n==null?'N/A':(100*n).toFixed(2)+'%'}
function datetime(s:string){return s.replace('T',' ').slice(0,16)}
async function refresh(){
 loading.value=true
 errors.value=[]
 const checks=await Promise.allSettled([
  apiGet<{total:number}>('/datasets'),
  apiGet<Counts>('/bills/summary'),
  apiGet<{items:Report[];total:number}>('/reports?page=1&page_size=5'),
  apiGet<IssueCounts>('/quality/overview')
 ])
 if(checks[0].status==='fulfilled') datasets.value=checks[0].value.total;else errors.value.push('测试集')
 if(checks[1].status==='fulfilled') bills.value=checks[1].value;else errors.value.push('标注')
 if(checks[2].status==='fulfilled'){reportCount.value=checks[2].value.total;latest.value=checks[2].value.items}else errors.value.push('报告')
 if(checks[3].status==='fulfilled') issues.value=checks[3].value;else errors.value.push('质量')
 loading.value=false
}
onMounted(()=>{void refresh()})
</script>

<template>
 <section class="page-heading dashboard-heading">
  <div><h1>工作台</h1><p>集中查看测试数据、标注进度、历史评测与待办事项</p></div>
  <el-button :loading="loading" @click="refresh"><AppIcon name="refresh" :size="15"/>刷新数据</el-button>
 </section>
 <div class="notice dashboard-safety"><strong>本地安全模式</strong><span>原始数据只读；当前不会访问客户 X 盘或调用真实 IDP 上传接口。</span></div>
 <el-alert v-if="errors.length" :title="'部分数据暂不可用：'+errors.join('、')" type="warning" show-icon :closable="false" class="dashboard-warning"/>
 <section class="ui-kpi-grid dashboard-kpis" aria-label="平台概览">
  <RouterLink to="/datasets" class="ui-kpi"><small>测试集数量</small><strong>{{datasets??'—'}}</strong><span>查看测试集 <AppIcon name="arrow" :size="13"/></span></RouterLink>
  <RouterLink to="/annotation" class="ui-kpi"><small>待标注账票</small><strong>{{bills?.unannotated??'—'}}</strong><span>标注完成率 {{bills?completion+'%':'—'}}</span></RouterLink>
  <RouterLink to="/reports" class="ui-kpi"><small>历史评测报告</small><strong>{{reportCount??'—'}}</strong><span>查看评测记录 <AppIcon name="arrow" :size="13"/></span></RouterLink>
  <RouterLink to="/reports" class="ui-kpi"><small>最新有效字段精度</small><strong>{{latest.length?percent(latest[0]?.summary.metrics.valid_accuracy):'—'}}</strong><span>{{latest.length?latest[0]?.recognition_date:'暂无评测数据'}}</span></RouterLink>
 </section>
 <div class="dashboard-content-grid">
  <section class="ui-section">
   <div class="ui-section-heading"><div><h2>最近评测报告</h2><p>由最新生成的评测快照展示，不重新计算历史指标</p></div><RouterLink to="/reports" class="dashboard-link">全部报告 <AppIcon name="arrow" :size="14"/></RouterLink></div>
   <el-table :data="latest" size="small" empty-text="暂无历史评测报告" v-loading="loading">
    <el-table-column prop="recognition_date" label="识别日期" min-width="110"/>
    <el-table-column label="有效字段精度" min-width="130"><template #default="{row}">{{percent(row.summary.metrics.valid_accuracy)}}</template></el-table-column>
    <el-table-column label="参与 / 排除" width="115"><template #default="{row}">{{row.summary.evaluated_bills}} / {{row.summary.excluded_bills}}</template></el-table-column>
    <el-table-column label="生成时间" min-width="150"><template #default="{row}">{{datetime(row.created_at)}}</template></el-table-column>
    <el-table-column label="操作" width="80"><template #default="{row}"><a class="dashboard-link" :href="'/api/v1/reports/'+row.run_id+'/html'" target="_blank" rel="noopener">查看</a></template></el-table-column>
   </el-table>
  </section>
  <section class="ui-section">
   <div class="ui-section-heading"><div><h2>待办事项</h2><p>优先处理未标注与质量问题</p></div></div>
   <RouterLink class="dashboard-task" to="/annotation"><div class="task-icon"><AppIcon name="edit"/></div><div><strong>待标注账票</strong><small>继续完善标准答案</small></div><b>{{bills?.unannotated??'—'}}</b><AppIcon name="chevron" :size="15"/></RouterLink>
   <RouterLink class="dashboard-task" to="/exceptions"><div class="task-icon"><AppIcon name="alert"/></div><div><strong>账票异常</strong><small>检查关联数据异常</small></div><b>{{bills?.exceptions??'—'}}</b><AppIcon name="chevron" :size="15"/></RouterLink>
   <RouterLink class="dashboard-task" to="/quality"><div class="task-icon"><AppIcon name="quality"/></div><div><strong>待确认质量问题</strong><small>查看评测异常线索</small></div><b>{{issues?.open??'—'}}</b><AppIcon name="chevron" :size="15"/></RouterLink>
   <div class="dashboard-mini-progress"><div><span>标注完成率</span><b>{{bills?completion+'%':'—'}}</b></div><el-progress :percentage="completion" :show-text="false" :stroke-width="7"/></div>
  </section>
 </div>
 <section class="ui-section dashboard-quick">
  <div class="ui-section-heading"><div><h2>快捷入口</h2><p>按照数据准备、识别、标注、评测的顺序进行</p></div></div>
  <div class="quick-grid">
   <RouterLink to="/datasets"><AppIcon name="database" :size="19"/><span>管理测试集</span><AppIcon name="arrow" :size="14"/></RouterLink>
   <RouterLink to="/recognition"><AppIcon name="scan" :size="19"/><span>查看识别任务</span><AppIcon name="arrow" :size="14"/></RouterLink>
   <RouterLink to="/annotation"><AppIcon name="edit" :size="19"/><span>标注标准答案</span><AppIcon name="arrow" :size="14"/></RouterLink>
   <RouterLink to="/evaluation"><AppIcon name="chart" :size="19"/><span>开始精度评测</span><AppIcon name="arrow" :size="14"/></RouterLink>
  </div>
 </section>
</template>

<style scoped>
.dashboard-heading{display:flex}.dashboard-safety{margin-bottom:14px}.dashboard-warning{margin:0 0 14px}.dashboard-kpis{margin:0 0 14px}.dashboard-kpis .ui-kpi{text-decoration:none;transition:border-color .15s}.dashboard-kpis .ui-kpi:hover{border-color:#93c5fd}.dashboard-kpis .ui-kpi span{display:flex;gap:5px;align-items:center;color:#64748b;font-size:11px;margin-top:9px}.dashboard-content-grid{display:grid;grid-template-columns:minmax(0,1.6fr) minmax(300px,1fr);gap:14px;margin-bottom:14px}.dashboard-link{display:inline-flex;align-items:center;gap:4px;color:#2563eb;font-size:12px;white-space:nowrap}.dashboard-link:hover{text-decoration:underline}.dashboard-task{display:flex;align-items:center;gap:12px;padding:14px 3px;border-bottom:1px solid #edf2f7;color:#334155}.dashboard-task:hover{background:#f8fafc}.dashboard-task>div:nth-child(2){flex:1;min-width:0}.dashboard-task strong{font-size:13px;display:block}.dashboard-task small{display:block;font-size:11px;color:#64748b;margin-top:5px}.dashboard-task b{font-size:16px;color:#0f172a}.task-icon{width:34px;height:34px;flex:0 0 34px;display:grid;place-items:center;border-radius:8px;background:#eff6ff;color:#2563eb}.dashboard-mini-progress{padding-top:18px}.dashboard-mini-progress>div:first-child{display:flex;justify-content:space-between;font-size:12px;margin-bottom:9px}.dashboard-mini-progress span{color:#64748b}.dashboard-quick{margin-bottom:8px}.quick-grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px}.quick-grid a{display:flex;gap:8px;align-items:center;background:#f8fafc;border:1px solid #e2e8f0;padding:13px 12px;border-radius:6px;color:#334155;font-size:12px}.quick-grid a:hover{border-color:#93c5fd;color:#2563eb}.quick-grid a span{flex:1}.quick-grid svg:first-child{color:#2563eb}
@media(max-width:1200px){.dashboard-content-grid{grid-template-columns:1fr}.quick-grid{grid-template-columns:repeat(2,minmax(0,1fr))}}@media(max-width:600px){.quick-grid{grid-template-columns:1fr}.dashboard-heading{gap:10px}}
</style>