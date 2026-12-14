from pathlib import Path
p=Path('frontend/src/views/settings/SettingsView.vue')
s=p.read_text(encoding='utf-8')
s=s.replace("import { computed, onMounted, ref } from 'vue'", "import { computed, onMounted, ref } from 'vue'")
s=s.replace("const applying = ref(false)","""const applying = ref(false)
const activeSection=ref('env')
const historyOpen=ref(false)
const reclassifyOpen=ref(false)
const showSafety=ref(false)
""")
a=s.index('<template>')
b=s.index('<style scoped>')
t=s[a:b]
mapping=t[t.index('  <section id="settings-mapping"'):t.index('  <section id="settings-reclassify"')]
reclassify=t[t.index('  <section id="settings-reclassify"'):t.index('  <section class="safety-note"')]
safety=t[t.index('  <section class="safety-note"'):t.rindex('</template>')]
history_start=mapping.index('    <div id="settings-history"')
history_end=mapping.index('\n  </section>',history_start)
history=mapping[history_start:history_end]
mapping=mapping[:history_start]+mapping[history_end:]
# remove fixed non-editable technical strategy field, retain classification field.
mapping=mapping.replace('''      <div>
        <label>分类策略</label>
        <el-input model-value="RESULT_JSON_FIELD_MAPPING" disabled/>
      </div>
''','')
mapping=mapping.replace('分类值映射','分类映射').replace('RESULT JSON 字段值','原始字段值')
mapping=mapping.replace('    <div class="mapping-footnote">\n      <span>空映射表示不自动分类；未匹配值将保持 UNKNOWN。</span>\n      <span>无需标注对应映射值为 null。</span>\n    </div>', '    <p class="compact-note">未匹配的字段值保持未分类；选择「无需标注」时不生成分类结果。</p>')
mapping=mapping.replace('<strong>01 · 分类映射配置</strong>', '<strong>分类规则</strong>')
mapping=mapping.replace('<el-button size="small" :loading="loading" @click="loadConfig">刷新配置</el-button>','<div class="inline-actions"><el-button size="small" @click="historyOpen=true">版本历史</el-button><el-button size="small" :loading="loading" @click="loadConfig">刷新</el-button></div>')
reclassify=reclassify.replace('<strong>02 · 已有账票重新分类</strong>','<strong>已有账票重新分类</strong>')
reclassify=reclassify.replace('  <section id="settings-reclassify" class="settings-card">','  <section id="settings-reclassify" class="settings-card compact-tool">')
# existing data protection rules preserved behind user-expand disclosure
safety=safety.replace('  <section class="safety-note">','  <section v-if="showSafety" class="safety-note">')
replacement='''<template>
 <section class="page-heading">
  <div><h1>系统配置</h1><p>统一管理 API 环境、账票类型、业务场景和分类规则。</p></div>
 </section>
 <section class="settings-shell">
  <el-tabs v-model="activeSection" class="unified-tabs">
   <el-tab-pane label="API 环境" name="env"/>
   <el-tab-pane label="账票类型" name="bill"/>
   <el-tab-pane label="业务场景" name="scene"/>
   <el-tab-pane label="分类规则" name="rules"/>
   <el-tab-pane label="高级工具" name="tools"/>
  </el-tabs>
  <Phase10Configuration v-if="['env','bill','scene'].includes(activeSection)" :active-section="activeSection" @section-change="activeSection=$event"/>
  <template v-if="activeSection==='rules'">
'''+mapping+'''  </template>
  <template v-if="activeSection==='tools'">
   <div class="tools-intro"><strong>高级工具</strong><p>低频维护和开发诊断功能集中管理，日常识别不需要使用。</p></div>
   <div class="tool-item">
    <div><strong>已有账票重新分类</strong><p>先预览影响范围，再确认执行。不会重新调用 IDP 识别。</p></div>
    <el-button @click="reclassifyOpen=!reclassifyOpen">{{reclassifyOpen?'收起':'进入'}}</el-button>
   </div>
   <div v-if="reclassifyOpen">
'''+reclassify+'''   </div>
   <div class="tool-item">
    <div><strong>开发调试</strong><p>模拟任务、手动上传与导出仅供调试使用。</p></div>
    <RouterLink class="tool-link" to="/recognition/debug">进入</RouterLink>
   </div>
   <div class="tool-item">
    <div><strong>数据保护规则</strong><p>查看原始文件和历史报告的保护策略。</p></div>
    <el-button @click="showSafety=!showSafety">{{showSafety?'收起':'查看'}}</el-button>
   </div>
'''+safety+'''  </template>
 </section>
 <el-drawer v-model="historyOpen" title="分类规则版本历史" :size="'min(840px,95vw)'" append-to-body>
'''+history+'''
 </el-drawer>
</template>

'''
s=s[:a]+replacement+s[b:]
s=s.replace("import { RouterLink } from 'vue-router'","import { RouterLink } from 'vue-router'")
s+='''<style scoped>
.settings-shell{background:#fff;border:1px solid #e2e8f0;border-radius:12px;padding:14px 20px 22px}
.unified-tabs{margin-bottom:12px}
.settings-shell :deep(.el-tabs__nav-wrap){overflow:auto}
.settings-shell :deep(.el-tabs__item){font-weight:500}
.inline-actions,.tool-item{display:flex;align-items:center;justify-content:space-between;gap:12px}
.tool-item{border:1px solid #e2e8f0;border-radius:9px;padding:15px 18px;margin:12px 0}
.tool-item strong,.tools-intro strong{font-size:14px;color:#0f172a}
.tool-item p,.tools-intro p,.compact-note{margin:5px 0 0;font-size:12px;color:#64748b}
.tools-intro{margin:14px 0 20px}.tool-link{color:#2563eb;font-size:13px}
.settings-shell :deep(.settings-card){border:none;padding:10px 0 14px;background:transparent}
.settings-shell :deep(.card-heading){margin-bottom:12px}
.settings-shell :deep(.config-fields){grid-template-columns:minmax(0,420px)}
.settings-shell :deep(.config-fields label){font-size:12px}
@media(max-width:680px){.settings-shell{padding:10px}.tool-item{align-items:flex-start;flex-direction:column}}
</style>
'''
p.write_text(s,encoding='utf-8')
print('SETTINGS_REWRITE_OK',len(s),len(mapping),len(history),len(reclassify))
