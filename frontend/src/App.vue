<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { RouterLink, RouterView, useRoute } from 'vue-router'
import AppIcon from './components/AppIcon.vue'
import { usePlatformStore } from './stores/platform'
import { apiGet } from './api/client'

const route=useRoute()
const platform=usePlatformStore()
const title=computed(()=>String(route.meta.title ?? '工作台'))
const collapsed=ref(false)
const mobileOpen=ref(false)
const liveEnabled=ref(false)
const groups=[
 {label:'概览',items:[{label:'工作台',path:'/',icon:'dashboard'}]},
 {label:'数据与评测',items:[{label:'测试集管理',path:'/datasets',icon:'database'},{label:'识别任务',path:'/recognition',icon:'scan'},{label:'标准答案',path:'/annotation',icon:'edit'},{label:'精度评测',path:'/evaluation',icon:'chart'},{label:'历史报告',path:'/reports',icon:'reports'}]},
 {label:'质量管理',items:[{label:'质量分析',path:'/quality',icon:'quality'},{label:'异常管理',path:'/exceptions',icon:'alert'}]},
 {label:'系统管理',items:[{label:'系统配置',path:'/settings',icon:'settings'},{label:'运行日志',path:'/logs',icon:'file'}]}
]
function navigate(){mobileOpen.value=false}
onMounted(()=>{void platform.checkHealth();void apiGet<{live_api_enabled:boolean}>('/phase118/runtime').then(r=>{liveEnabled.value=r.live_api_enabled}).catch(()=>{})})
</script>
<template>
 <div class="app-layout" :class="{'sidebar-collapsed':collapsed,'mobile-open':mobileOpen}">
  <button v-if="mobileOpen" class="mobile-backdrop" aria-label="关闭导航" @click="mobileOpen=false"/>
  <aside class="app-sidebar" aria-label="侧边栏">
   <div class="app-brand">
    <div class="brand-icon">C</div>
    <div class="brand-copy"><strong>IDP Platform</strong><small>精度评测平台</small></div>
    <button class="sidebar-toggle" type="button" :aria-label="collapsed?'展开导航':'收起导航'" @click="collapsed=!collapsed"><AppIcon name="panel" :size="17"/></button>
   </div>
   <nav class="app-navigation" aria-label="主导航">
    <section v-for="group in groups" :key="group.label" class="nav-group">
     <div class="nav-group-label">{{group.label}}</div>
     <RouterLink v-for="item in group.items" :key="item.path" :to="item.path" :title="item.label" class="nav-link" :class="{selected:route.path===item.path}" :aria-current="route.path===item.path?'page':undefined" @click="navigate">
      <AppIcon :name="item.icon" :size="17"/><span class="nav-text">{{item.label}}</span>
     </RouterLink>
    </section>
   </nav>
   <div class="sidebar-environment"><span class="environment-dot"/><div><strong>识别服务</strong><small>{{liveEnabled?'真实 IDP API 已启用':'真实 IDP API 未启用'}}</small></div></div>
  </aside>
  <div class="app-main">
   <header class="app-topbar">
    <div class="topbar-left"><button class="mobile-menu" aria-label="打开导航" @click="mobileOpen=true"><AppIcon name="menu"/></button><button class="topbar-collapse" :aria-label="collapsed?'展开侧栏':'折叠侧栏'" @click="collapsed=!collapsed"><AppIcon name="panel" :size="16"/></button><div class="breadcrumb"><RouterLink to="/">工作空间</RouterLink><AppIcon name="chevron" :size="14"/><strong>{{title}}</strong></div></div>
    <div class="top-status" :class="{bad:!platform.health}" role="status"><i/>{{platform.health?'本地 API 正常':'API 未连接'}}</div>
   </header>
   <main class="app-content"><RouterView/></main>
   <footer class="app-footer">IDP 精度评测平台</footer>
  </div>
 </div>
</template>
