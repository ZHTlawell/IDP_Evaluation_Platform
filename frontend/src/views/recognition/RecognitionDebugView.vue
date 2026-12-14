<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { apiGet } from '../../api/client'
import LegacyRecognitionView from './LegacyRecognitionView.vue'
import Phase10TaskConfig from './Phase10TaskConfig.vue'

type Dataset={id:string;name:string;source_root:string}
type SourceFile={id:string;relative_path:string}
const datasets=ref<Dataset[]>([])
const datasetId=ref('')
const recognitionDate=ref(new Date().toLocaleDateString('sv-SE'))
const sourceFiles=ref<SourceFile[]>([])
const fileIds=ref<string[]>([])
const allFileCount=computed(()=>sourceFiles.value.length)
onMounted(async()=>{
 try{
  const r=await apiGet<{items:Dataset[]}>('/datasets')
  datasets.value=r.items
 }catch(err){ElMessage.error(err instanceof Error?err.message:String(err))}
})
async function loadFiles(){
 fileIds.value=[]
 sourceFiles.value=[]
 if(!datasetId.value)return
 try{
  let page=1
  while(true){
   const r=await apiGet<{items:SourceFile[];total:number}>('/datasets/'+datasetId.value+'/files?page='+page+'&page_size=200')
   sourceFiles.value.push(...r.items)
   if(sourceFiles.value.length>=r.total||!r.items.length)break
   page++
  }
 }catch(err){ElMessage.error(err instanceof Error?err.message:String(err))}
}
</script>

<template>
 <section class="page-heading">
  <div><h1>识别任务调试</h1><p>开发和故障排查专用，请勿在日常识别中使用。</p></div>
  <el-tag type="warning" effect="plain">高级调试</el-tag>
 </section>
 <el-alert type="warning" :closable="false" title="本页包含模拟任务及可触发真实外部请求的调试操作；正式识别请使用「识别任务」页面。" style="margin-bottom:14px"/>
 <el-collapse>
  <el-collapse-item title="旧版模拟任务与本地扫描" name="legacy">
   <LegacyRecognitionView/>
  </el-collapse-item>
  <el-collapse-item title="手动 API 任务、批次与导出控制" name="manual">
   <div class="phase2-panel" style="margin:14px 0">
    <div class="phase2-form">
     <div class="phase2-field"><label>数据集</label><el-select v-model="datasetId" filterable clearable placeholder="选择现有数据集" @change="loadFiles"><el-option v-for="d in datasets" :key="d.id" :label="d.name" :value="d.id"/></el-select></div>
     <div class="phase2-field"><label>识别日期</label><el-date-picker v-model="recognitionDate" type="date" value-format="YYYY-MM-DD" style="width:100%"/></div>
    </div>
   </div>
   <Phase10TaskConfig v-if="datasetId" :dataset-id="datasetId" :recognition-date="recognitionDate" :file-ids="fileIds" :all-file-count="allFileCount"/>
  </el-collapse-item>
 </el-collapse>
</template>

<style scoped>
.phase2-panel{background:#fff;border:1px solid #e2e8f0;border-radius:10px;padding:16px}
.phase2-form{display:grid;grid-template-columns:1fr 1fr;gap:14px}
.phase2-field label{display:block;color:#64748b;font-size:12px;margin-bottom:6px}
@media(max-width:650px){.phase2-form{grid-template-columns:1fr}}
</style>
