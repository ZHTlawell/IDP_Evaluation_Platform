<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { apiGet, apiPost, apiPut } from '../../api/client'
import PaginatedTable from '../../components/PaginatedTable.vue'

type BillType={code:string;name:string;description:string;enabled:boolean}
type Environment={code:string;name:string;base_url:string;credential_env_var?:string|null;api_key_configured?:boolean;credential_source?:string;enabled:boolean}
type Scene={id:string;name:string;description:string;enabled:boolean;version:number;bill_type_codes:string[];environment_scene_ids:Record<string,string>}
type Binding={id:string;bill_type_code:string;environment_code:string;scene_id:string;scene_name:string|null;remote_scene_id:string|null;is_default:boolean;scene_enabled:boolean}
const billTypes=ref<BillType[]>([]),envs=ref<Environment[]>([]),scenes=ref<Scene[]>([]),bindings=ref<Binding[]>([])
const selectedBillType=ref(''),selectedEnvironment=ref('TEST'),defaultScene=ref('')
const busy=ref(false),editBill=ref(''),editEnv=ref(''),editScene=ref('')
const bill=ref<BillType>({code:'',name:'',description:'',enabled:true})
const env=ref<Environment>({code:'TEST',name:'',base_url:'',enabled:true})
const apiKeyInput=ref('')
type ConnectionResult={connected:boolean;http_status:number|null;error_code:string|null;duration_ms:number;tls_trust_mode:string}
const connectionBusy=ref('')
const connectionResults=ref<Record<string,ConnectionResult>>({})
async function testConnection(code:string){
 connectionBusy.value=code
 try{
  const result=await apiPost<ConnectionResult>('/phase10/environments/'+encodeURIComponent(code)+'/test-connection')
  connectionResults.value={...connectionResults.value,[code]:result}
  if(result.connected)ElMessage.success('HTTPS 连接成功（HTTP '+result.http_status+'），证书校验通过')
  else ElMessage.warning('连接失败：'+(result.error_code??'UNKNOWN'))
 }catch(e){ElMessage.error(e instanceof Error?e.message:String(e))}
 finally{connectionBusy.value=''}
}
const scene=ref({name:'',description:'',enabled:true,bill_type_codes:[] as string[],environment_scene_ids:{} as Record<string,string>})
const sceneIds=ref<Record<string,string>>({})
const enabledEnvs=computed(()=>envs.value.filter(e=>e.enabled))
const hasAnyEnvironment=computed(()=>envs.value.length>0)
const hasEnabledEnvironment=computed(()=>enabledEnvs.value.length>0)
const props=defineProps<{activeSection?:string}>()
const emit=defineEmits<{sectionChange:[value:string]}>()
const activeTab=computed({
 get:()=>props.activeSection==='bill'?'bill-types':props.activeSection==='scene'?'scenes':'environments',
 set:(value:string)=>emit('sectionChange',value==='bill-types'?'bill':value==='scenes'?'scene':'env')
})
const editorOpen=ref(false)
const editorTitle=computed(()=>activeTab.value==='bill-types'?'账票类型':activeTab.value==='environments'?'API 环境':'业务场景')
const defaultEditorOpen=ref(false)
const keyword=ref('')
const visibleBillTypes=computed(()=>billTypes.value.filter(b=>(b.code+' '+b.name).toLowerCase().includes(keyword.value.toLowerCase())))
const visibleScenes=computed(()=>scenes.value.filter(s=>(s.name+' '+s.bill_type_codes.join(' ')).toLowerCase().includes(keyword.value.toLowerCase())))
const visibleEnvs=computed(()=>envs.value.filter(e=>(e.name+' '+e.code).toLowerCase().includes(keyword.value.toLowerCase())))
const sceneIdMissing=computed(()=>!hasEnabledEnvironment.value)
const enabledTypes=computed(()=>billTypes.value.filter(e=>e.enabled))
const availableBindings=computed(()=>bindings.value.filter(b=>b.bill_type_code===selectedBillType.value&&b.environment_code===selectedEnvironment.value&&b.scene_enabled))
const currentDefault=computed(()=>availableBindings.value.find(b=>b.is_default)?.scene_id??'')

async function reload(){
 try{
  const [b,e,s,links]=await Promise.all([
   apiGet<{items:BillType[]}>('/phase10/bill-types'),
   apiGet<{items:Environment[]}>('/phase10/environments'),
   apiGet<{items:Scene[]}>('/phase10/scenes'),
   apiGet<{items:Binding[]}>('/phase10/scene-bindings')])
  billTypes.value=b.items;envs.value=e.items;scenes.value=s.items;bindings.value=links.items
  if(!billTypes.value.some(b=>b.code===selectedBillType.value))selectedBillType.value=billTypes.value[0]?.code??''
  if(!envs.value.some(e=>e.code===selectedEnvironment.value))selectedEnvironment.value=envs.value[0]?.code??''
 }catch(ex){ElMessage.error(ex instanceof Error?ex.message:String(ex))}
}
function resetBill(){bill.value={code:'',name:'',description:'',enabled:true};editBill.value=''}
function resetEnv(){env.value={code:'TEST',name:'',base_url:'',enabled:true};apiKeyInput.value='';editEnv.value=''}
function resetScene(){scene.value={name:'',description:'',enabled:true,bill_type_codes:[],environment_scene_ids:{}};sceneIds.value={};editScene.value=''}
function goToEnvironment(){activeTab.value='environments'}
function pickBill(row:BillType){bill.value={...row};editBill.value=row.code;activeTab.value='bill-types';editorOpen.value=true}
function pickEnv(row:Environment){env.value={...row};apiKeyInput.value='';editEnv.value=row.code;activeTab.value='environments';editorOpen.value=true}
function pickScene(row:Scene){scene.value={name:row.name,description:row.description,enabled:row.enabled,bill_type_codes:[...row.bill_type_codes],environment_scene_ids:{...row.environment_scene_ids}};sceneIds.value={...row.environment_scene_ids};editScene.value=row.id;activeTab.value='scenes';editorOpen.value=true}
function addBill(){resetBill();activeTab.value='bill-types';editorOpen.value=true}
function addEnv(){resetEnv();activeTab.value='environments';editorOpen.value=true}
function addScene(){resetScene();activeTab.value='scenes';editorOpen.value=true}
function openDefaults(){defaultScene.value=currentDefault.value;defaultEditorOpen.value=true}
function refreshDefaultSelection(){defaultScene.value=currentDefault.value}
async function saveBill(){
 busy.value=true
 try{
  if(editBill.value) await apiPut('/phase10/bill-types/'+encodeURIComponent(editBill.value),bill.value)
  else await apiPost('/phase10/bill-types',bill.value)
  ElMessage.success('账票类型已保存');resetBill();editorOpen.value=false;await reload()
 }catch(e){ElMessage.error(e instanceof Error?e.message:String(e))}
 finally{busy.value=false}
}
async function saveEnv(){
 busy.value=true
 try{
  const payload={code:env.value.code,name:env.value.name,base_url:env.value.base_url,
   enabled:env.value.enabled,...(apiKeyInput.value.trim()?{api_key:apiKeyInput.value.trim()}:{})}
  if(editEnv.value) await apiPut('/phase10/environments/'+encodeURIComponent(editEnv.value),payload)
  else await apiPost('/phase10/environments',payload)
  ElMessage.success('API 环境已保存');resetEnv();editorOpen.value=false;await reload()
 }catch(e){ElMessage.error(e instanceof Error?e.message:String(e))}
 finally{busy.value=false}
}
async function saveDefault(){
 if(!selectedBillType.value||!selectedEnvironment.value||!defaultScene.value)return
 busy.value=true
 try{
  await apiPut('/phase10/bill-types/'+encodeURIComponent(selectedBillType.value)+'/environments/'+encodeURIComponent(selectedEnvironment.value)+'/default-scene',{scene_id:defaultScene.value})
  ElMessage.success('默认业务场景已更新');await reload()
 }catch(e){ElMessage.error(e instanceof Error?e.message:String(e))}
 finally{busy.value=false}
}
async function saveScene(){
 const mapped=Object.fromEntries(Object.entries(sceneIds.value).filter(([_,id])=>id.trim()).map(([code,id])=>[code,id.trim()]))
 busy.value=true
 try{
  const body={...scene.value,environment_scene_ids:mapped}
  if(editScene.value) await apiPut('/phase10/scenes/'+editScene.value,body)
  else await apiPost('/phase10/scenes',body)
  ElMessage.success('业务场景已保存');resetScene();editorOpen.value=false;await reload()
 }catch(e){ElMessage.error(e instanceof Error?e.message:String(e))}
 finally{busy.value=false}
}
onMounted(()=>{void reload()})
</script>
<template>
 <div class="phase10-config" aria-label="基础配置">
  <div class="settings-pane-head">
   <div><h2>{{activeTab==='environments'?'API 环境':activeTab==='bill-types'?'账票类型':'业务场景'}}</h2><p>配置保存在本地，新识别任务使用最新配置；历史任务快照不变。</p></div>
   <el-button size="small" @click="reload">刷新</el-button>
  </div>
  <div class="config-toolbar">
   <el-input v-model="keyword" clearable placeholder="搜索名称或代码" style="max-width:280px" />
   <el-button type="primary" v-if="activeTab==='environments'" @click="addEnv">新增环境</el-button>
   <el-button type="primary" v-if="activeTab==='bill-types'" @click="addBill">新增账票类型</el-button>
   <el-button type="primary" v-if="activeTab==='scenes'" @click="addScene">新增业务场景</el-button>
  </div>
  <div v-show="activeTab==='environments'">

    <PaginatedTable :data="visibleEnvs" border size="small"><el-table-column prop="code" label="环境" width="85"/><el-table-column prop="name" label="名称" min-width="100"/><el-table-column prop="base_url" label="地址" min-width="230" show-overflow-tooltip/><el-table-column label="凭证" width="90"><template #default="{row}">{{row.api_key_configured?'已配置':row.credential_env_var?'旧版引用':'未配置'}}</template></el-table-column><el-table-column label="状态" width="90"><template #default="{row}">{{row.enabled?'启用':'停用'}}</template></el-table-column><el-table-column label="操作" width="170"><template #default="{row}"><el-button link @click="pickEnv(row)">编辑</el-button><el-button link :loading="connectionBusy===row.code" :disabled="!row.enabled" @click="testConnection(row.code)">测试连接</el-button></template></el-table-column></PaginatedTable>
    <el-alert v-if="Object.keys(connectionResults).length" type="info" :closable="false" style="margin-top:12px" title="测试连接仅验证已保存环境的 HTTPS 通信，不验证 API Key 权限，也不会上传文件。"/>

  </div>
  <div v-show="activeTab==='bill-types'">

    <PaginatedTable :data="visibleBillTypes" border size="small" empty-text="暂无账票类型">
     <el-table-column prop="code" label="代码" min-width="140"/><el-table-column prop="name" label="名称" min-width="170"/>
     <el-table-column label="状态" width="85"><template #default="{row}">{{row.enabled?'启用':'停用'}}</template></el-table-column>
     <el-table-column label="操作" width="95"><template #default="{row}"><el-button link type="primary" @click="pickBill(row)">编辑</el-button></template></el-table-column>
    </PaginatedTable>

  </div>
  <div v-show="activeTab==='scenes'">

    <PaginatedTable :data="visibleScenes" border size="small"><el-table-column prop="name" label="场景名称" min-width="160"/><el-table-column label="账票类型" min-width="175"><template #default="{row}">{{row.bill_type_codes.join('、')}}</template></el-table-column><el-table-column label="业务场景 ID（按API环境）" min-width="180"><template #default="{row}">{{Object.entries(row.environment_scene_ids).map(([e,id])=>e+': '+id).join('；')}}</template></el-table-column><el-table-column label="版本" width="70"><template #default="{row}">V{{row.version}}</template></el-table-column><el-table-column label="状态" width="75"><template #default="{row}">{{row.enabled?'启用':'停用'}}</template></el-table-column><el-table-column label="操作" width="90"><template #default="{row}"><el-button link @click="pickScene(row)">编辑</el-button></template></el-table-column></PaginatedTable>

   <div class="default-summary">
    <div><strong>账票默认场景</strong><p>按账票类型、API 环境设置默认 Scene ID；不更改已有任务。</p></div>
    <el-button @click="openDefaults">管理默认绑定</el-button>
   </div>
  </div>
  <el-dialog v-model="editorOpen" :title="editEnv||editBill||editScene?'编辑'+editorTitle:'新增'+editorTitle" width="min(720px,95vw)" append-to-body destroy-on-close @closed="resetBill();resetEnv();resetScene()">
   <template v-if="activeTab==='environments'">
    <el-form label-position="top">
     <el-row :gutter="12">
      <el-col :span="5"><el-form-item label="环境代码"><el-select v-model="env.code" :disabled="!!editEnv"><el-option label="TEST" value="TEST"/><el-option label="SAAS" value="SAAS"/></el-select></el-form-item></el-col>
      <el-col :span="7"><el-form-item label="名称"><el-input v-model="env.name" placeholder="如：内网测试"/></el-form-item></el-col>
      <el-col :span="12"><el-form-item label="接口地址"><el-input v-model="env.base_url" placeholder="https://example.com/api/admin-api"/></el-form-item></el-col>
      <el-col :span="12"><el-form-item label="API Key / Token"><el-input v-model="apiKeyInput" type="password" show-password autocomplete="new-password" :placeholder="editEnv&&env.api_key_configured?'已配置；留空表示不修改':'直接输入 API Key / Token'"/></el-form-item><small v-if="editEnv&&env.api_key_configured" class="scene-id-hint">已有密钥已加密保存；留空保留，输入新密钥会替换。</small></el-col>
     </el-row>
     <el-form-item><el-switch v-model="env.enabled" active-text="启用"/><el-button type="primary" :loading="busy" :disabled="!env.name.trim()||!env.base_url.trim()||(!editEnv&&!apiKeyInput.trim())" @click="saveEnv">{{editEnv?'保存修改':'新增环境'}}</el-button><el-button @click="resetEnv">清空</el-button></el-form-item>
    </el-form>
    <p class="field-note">API Key 在本机加密保存；编辑时留空表示保留原密钥。TEST HTTP 仅允许白名单，SAAS 必须 HTTPS。证书信任方式由本地 config/platform.yaml 的 idp.tls_trust_mode 控制（certifi/windows/custom_ca）。保存后可在环境列表点击「测试连接」。</p>
   </template>
   <template v-else-if="activeTab==='bill-types'">
    <el-form label-position="top">
     <el-row :gutter="12">
      <el-col :span="6"><el-form-item label="账票代码"><el-input v-model="bill.code" :disabled="!!editBill" placeholder="例如 HG02-001"/></el-form-item></el-col>
      <el-col :span="9"><el-form-item label="账票名称"><el-input v-model="bill.name" placeholder="手动填写日文或中文名称"/></el-form-item></el-col>
      <el-col :span="9"><el-form-item label="备注"><el-input v-model="bill.description"/></el-form-item></el-col>
     </el-row>
     <el-form-item><el-switch v-model="bill.enabled" active-text="启用"/><el-button type="primary" :loading="busy" :disabled="!bill.code.trim()||!bill.name.trim()" @click="saveBill">{{editBill?'保存修改':'新增账票类型'}}</el-button><el-button @click="resetBill">清空</el-button></el-form-item>
    </el-form>
   </template>
   <template v-else-if="activeTab==='scenes'">
    <el-form label-position="top">
     <el-row :gutter="12">
      <el-col :span="11"><el-form-item label="业务场景名称"><el-input v-model="scene.name" placeholder="手动配置业务场景"/></el-form-item></el-col>
      <el-col :span="13"><el-form-item label="备注"><el-input v-model="scene.description"/></el-form-item></el-col>
     </el-row>
     <el-form-item label="绑定账票类型（多选）"><el-select v-model="scene.bill_type_codes" multiple filterable collapse-tags placeholder="选择已启用账票类型" style="width:100%"><el-option v-for="b in enabledTypes" :key="b.code" :value="b.code" :label="b.code+' / '+b.name"/></el-select></el-form-item>
     <div class="scene-id-section" data-testid="scene-id-section">
      <div class="scene-id-heading">
       <div><strong>业务场景 ID（sceneId）</strong><small>上传接口中的 sceneId，按 API 环境分别维护；与环境代码、地址不同</small></div>
       <el-button v-if="sceneIdMissing" type="primary" plain size="small" @click="goToEnvironment">{{hasAnyEnvironment?'前往启用 API 环境':'前往配置 API 环境'}}</el-button>
      </div>
      <el-alert v-if="sceneIdMissing" type="warning" :closable="false" show-icon :title="hasAnyEnvironment?'当前没有启用的 API 环境，暂不能填写 sceneId。请先启用环境。':'尚未创建 API 环境，暂不能填写 sceneId。请先配置 API 环境。'" style="margin:10px 0"/>
      <el-form-item v-if="sceneIdMissing" label="业务场景 ID（sceneId）· 待配置环境">
       <el-input disabled placeholder="请先配置并启用 API 环境，之后在此输入对应的 Scene ID"/>
      </el-form-item>
      <el-row v-else :gutter="12">
       <el-col v-for="e in enabledEnvs" :key="e.code" :xs="24" :sm="12">
        <el-form-item :label="'业务场景 ID（sceneId）· '+e.name+' ('+e.code+')'">
         <el-input v-model="sceneIds[e.code]" :placeholder="'请输入 '+e.code+' 环境对应的真实业务场景 ID'"/>
        </el-form-item>
       </el-col>
      </el-row>
      <p class="scene-id-hint">不同 API 环境可以配置不同 Scene ID；创建场景至少需要填写一个已启用环境的 Scene ID。此处只保存本地绑定，不会发起 IDP 请求。</p>
     </div>
     <el-form-item><el-switch v-model="scene.enabled" active-text="启用"/><el-button type="primary" :loading="busy" :disabled="!hasEnabledEnvironment||!scene.name.trim()||!scene.bill_type_codes.length||!enabledEnvs.some(e=>sceneIds[e.code]?.trim())" @click="saveScene">{{editScene?'保存场景新版本':'新增业务场景'}}</el-button><el-button @click="resetScene">清空</el-button></el-form-item>
    </el-form>
   </template>
  </el-dialog>
  <el-drawer v-model="defaultEditorOpen" title="账票默认场景" size="min(850px,95vw)" append-to-body>

    <el-alert type="warning" :closable="false" title="历史场景绑定已保留但不会自动设置默认项。请明确选择默认场景；默认场景影响新任务，不会修改已保存任务快照。" style="margin-bottom:14px"/>
    <el-row :gutter="12">
     <el-col :span="9"><el-form-item label="账票类型"><el-select v-model="selectedBillType" filterable style="width:100%" @change="refreshDefaultSelection"><el-option v-for="b in billTypes" :key="b.code" :value="b.code" :label="b.code+' / '+b.name"/></el-select></el-form-item></el-col>
     <el-col :span="5"><el-form-item label="API 环境"><el-select v-model="selectedEnvironment" style="width:100%" @change="refreshDefaultSelection"><el-option v-for="e in envs" :key="e.code" :value="e.code" :label="e.name+' ('+e.code+')'"/></el-select></el-form-item></el-col>
     <el-col :span="10"><el-form-item label="默认业务场景"><el-select v-model="defaultScene" clearable placeholder="选择要使用的默认 Scene ID" style="width:100%"><el-option v-for="b in availableBindings" :key="b.id" :value="b.scene_id" :label="b.scene_name+' · '+b.remote_scene_id"/></el-select></el-form-item></el-col>
    </el-row>
    <p class="phase2-hint">当前默认场景：{{availableBindings.find(b=>b.is_default)?.scene_name||'未配置（禁止自动匹配）'}} · {{availableBindings.find(b=>b.is_default)?.remote_scene_id||'—'}}</p>
    <el-button type="primary" :loading="busy" :disabled="!defaultScene||defaultScene===currentDefault" @click="saveDefault">保存默认场景</el-button>
    <PaginatedTable :data="bindings" border size="small" style="margin-top:14px" empty-text="暂无账票场景绑定，请先在业务场景绑定中维护">
     <el-table-column prop="bill_type_code" label="账票类型" min-width="125"/>
     <el-table-column prop="environment_code" label="API 环境" width="110"/>
     <el-table-column prop="scene_name" label="业务场景" min-width="170"/>
     <el-table-column prop="remote_scene_id" label="业务场景 ID (sceneId)" min-width="175"/>
     <el-table-column label="默认" width="90"><template #default="{row}">{{row.is_default?'默认':'可选'}}</template></el-table-column>
    </PaginatedTable>

  </el-drawer>
 </div>
</template>
<style scoped>
.phase10-card{margin-bottom:22px}.phase10-tabs{margin-top:16px}.phase10-tabs :deep(.el-form-item){margin-bottom:15px}.phase10-tabs :deep(.el-form-item__content){gap:9px}
.scene-id-section{border:1px solid var(--el-border-color-light);border-radius:6px;padding:14px 16px;margin:12px 0 16px}
.scene-id-heading{display:flex;justify-content:space-between;align-items:center;gap:14px;flex-wrap:wrap}
.scene-id-heading>div{display:flex;flex-direction:column;gap:5px}
.scene-id-heading strong{font-size:13px;color:var(--el-text-color-primary)}
.scene-id-heading small,.scene-id-hint{font-size:11px;color:var(--el-text-color-secondary)}
.scene-id-hint{margin:0;line-height:1.7}
.scene-id-section :deep(.el-row){margin-top:12px}
.phase10-config{min-height:240px}
.settings-pane-head{display:flex;align-items:flex-start;justify-content:space-between;gap:12px;margin-bottom:14px}
.settings-pane-head h2{font-size:15px;color:#0f172a;margin:0}
.settings-pane-head p{font-size:12px;color:#64748b;margin:6px 0 0}
.config-toolbar{display:flex;align-items:center;justify-content:space-between;gap:14px;margin-bottom:16px}
.default-summary{display:flex;align-items:center;justify-content:space-between;gap:14px;border:1px solid #e2e8f0;border-radius:9px;padding:13px 16px;margin-top:17px}
.default-summary strong{color:#0f172a;font-size:13px}
.default-summary p,.field-note{color:#64748b;font-size:12px;line-height:1.6;margin:5px 0 0}
@media(max-width:660px){.config-toolbar,.default-summary,.settings-pane-head{align-items:stretch;flex-direction:column}}
</style>
