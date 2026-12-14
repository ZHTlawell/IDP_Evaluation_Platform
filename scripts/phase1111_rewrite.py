from pathlib import Path
p=Path('frontend/src/views/settings/Phase10Configuration.vue')
s=p.read_text(encoding='utf-8')
s=s.replace("const activeTab=ref('bill-types')","const activeTab=ref('environments')\nconst editorOpen=ref(false)\nconst editorTitle=computed(()=>activeTab.value==='bill-types'?'账票类型':activeTab.value==='environments'?'API 环境':'业务场景')\nconst defaultEditorOpen=ref(false)\nconst keyword=ref('')\nconst visibleBillTypes=computed(()=>billTypes.value.filter(b=>(b.code+' '+b.name).toLowerCase().includes(keyword.value.toLowerCase())))\nconst visibleScenes=computed(()=>scenes.value.filter(s=>(s.name+' '+s.bill_type_codes.join(' ')).toLowerCase().includes(keyword.value.toLowerCase())))\nconst visibleEnvs=computed(()=>envs.value.filter(e=>(e.name+' '+e.code).toLowerCase().includes(keyword.value.toLowerCase())))")
s=s.replace("function pickBill(row:BillType){bill.value={...row};editBill.value=row.code}","function pickBill(row:BillType){bill.value={...row};editBill.value=row.code;activeTab.value='bill-types';editorOpen.value=true}")
s=s.replace("function pickEnv(row:Environment){env.value={...row};apiKeyInput.value='';editEnv.value=row.code}","function pickEnv(row:Environment){env.value={...row};apiKeyInput.value='';editEnv.value=row.code;activeTab.value='environments';editorOpen.value=true}")
s=s.replace("function pickScene(row:Scene){scene.value={name:row.name,description:row.description,enabled:row.enabled,bill_type_codes:[...row.bill_type_codes],environment_scene_ids:{...row.environment_scene_ids}};sceneIds.value={...row.environment_scene_ids};editScene.value=row.id}","function pickScene(row:Scene){scene.value={name:row.name,description:row.description,enabled:row.enabled,bill_type_codes:[...row.bill_type_codes],environment_scene_ids:{...row.environment_scene_ids}};sceneIds.value={...row.environment_scene_ids};editScene.value=row.id;activeTab.value='scenes';editorOpen.value=true}\nfunction addBill(){resetBill();activeTab.value='bill-types';editorOpen.value=true}\nfunction addEnv(){resetEnv();activeTab.value='environments';editorOpen.value=true}\nfunction addScene(){resetScene();activeTab.value='scenes';editorOpen.value=true}")
s=s.replace("ElMessage.success('账票类型已保存');resetBill();await reload()","ElMessage.success('账票类型已保存');resetBill();editorOpen.value=false;await reload()")
s=s.replace("ElMessage.success('API 环境已保存');resetEnv();await reload()","ElMessage.success('API 环境已保存');resetEnv();editorOpen.value=false;await reload()")
s=s.replace("ElMessage.success('业务场景已保存');resetScene();await reload()","ElMessage.success('业务场景已保存');resetScene();editorOpen.value=false;await reload()")
a=s.index('<template>')
b=s.index('<style scoped>')
t=s[a:b]
# Remove page-level section outer wrapper and its duplicated Phase 10 heading and alerts
start=t.index('  <el-tabs')
end=t.index('  </el-tabs>')+len('  </el-tabs>')
tabs=t[start:end]
# split panes from original, retaining entire forms and table wiring
labels=[('bill-types','账票类型'),('environments','API 环境'),('scenes','业务场景管理'),('defaults','账票默认场景')]
panes={}
for i,(code,label) in enumerate(labels):
    needle=f'   <el-tab-pane label="{label}" name="{code}">'
    st=tabs.index(needle)
    fin=tabs.index('   </el-tab-pane>',st)+len('   </el-tab-pane>')
    panes[code]=tabs[st+len(needle):fin-len('   </el-tab-pane>')]
# Extract forms and lists by explicit form closing / section markers
bill=panes['bill-types']; env=panes['environments']; scene=panes['scenes']; default=panes['defaults']
def split_form(source, form_token='<el-form'):
    i=source.index(form_token); e=source.index('</el-form>',i)+len('</el-form>')
    return source[i:e],source[e:]
billform,billlist=split_form(bill)
envform,envlist=split_form(env)
sceneform,scenelist=split_form(scene)
# Replace fixed alert in env listing with a single short note beneath editor only
envlist=envlist.replace('<el-alert title="API Key 使用 Windows DPAPI 加密后保存在本机数据库，列表不返回密钥；TEST HTTP 仅允许白名单主机，SAAS 必须 HTTPS。" type="info" :closable="false" />','')
# default form stays inline collapsed panel; do not change underlying POST mechanics
# Avoid long duplicated alert in scene main area
scenelist=scenelist.replace('<el-alert type="info" :closable="false" title="业务场景 ID（sceneId）是 IDP 上传时使用的业务标识；API 环境只决定访问哪个服务。一个账票类型可选多个场景，在每个环境下指定一个默认场景。" style="margin-bottom:12px"/>','')
# explicit separate drawer form, conditionally rendered based on current tab
# render form in dialog for env/bill/scene; default binding edit shown only on demand
replacement=f'''<template>
 <div class="phase10-config" aria-label="基础配置">
  <div class="settings-pane-head">
   <div><h2>{{{{activeTab==='environments'?'API 环境':activeTab==='bill-types'?'账票类型':'业务场景'}}}}</h2><p>配置保存在本地，新识别任务使用最新配置；历史任务快照不变。</p></div>
   <el-button size="small" @click="reload">刷新</el-button>
  </div>
  <div class="config-toolbar">
   <el-input v-model="keyword" clearable placeholder="搜索名称或代码" style="max-width:280px" />
   <el-button type="primary" v-if="activeTab==='environments'" @click="addEnv">新增环境</el-button>
   <el-button type="primary" v-if="activeTab==='bill-types'" @click="addBill">新增账票类型</el-button>
   <el-button type="primary" v-if="activeTab==='scenes'" @click="addScene">新增业务场景</el-button>
  </div>
  <div v-show="activeTab==='environments'">
   {envlist.replace(':data="envs"',':data="visibleEnvs"')}
  </div>
  <div v-show="activeTab==='bill-types'">
   {billlist.replace(':data="billTypes"',':data="visibleBillTypes"')}
  </div>
  <div v-show="activeTab==='scenes'">
   {scenelist.replace(':data="scenes"',':data="visibleScenes"')}
   <div class="default-summary">
    <div><strong>账票默认场景</strong><p>按账票类型、API 环境设置默认 Scene ID；不更改已有任务。</p></div>
    <el-button @click="defaultEditorOpen=true">管理默认绑定</el-button>
   </div>
  </div>
  <el-dialog v-model="editorOpen" :title="editEnv||editBill||editScene?'编辑'+editorTitle:'新增'+editorTitle" width="min(720px,95vw)" append-to-body destroy-on-close>
   <template v-if="activeTab==='environments'">
    {envform}
    <p class="field-note">API Key 在本机加密保存；编辑时留空表示保留原密钥。TEST HTTP 仅允许白名单，SAAS 必须 HTTPS。</p>
   </template>
   <template v-else-if="activeTab==='bill-types'">
    {billform}
   </template>
   <template v-else-if="activeTab==='scenes'">
    {sceneform}
   </template>
  </el-dialog>
  <el-drawer v-model="defaultEditorOpen" title="账票默认场景" size="min(850px,95vw)" append-to-body>
    {default}
  </el-drawer>
 </div>
</template>
'''
# use parent's tab prop in next step; for now activeTab internal
# rename same tab labels in dialog? current code intact
s=s[:a]+replacement+s[b:]
s += '\n'
p.write_text(s,encoding='utf-8')
print('PHASE10_REWRITE_OK',len(s), len(envform),len(sceneform),len(default))
