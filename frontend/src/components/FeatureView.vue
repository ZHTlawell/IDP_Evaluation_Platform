<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'
const route = useRoute()
const heading = computed(() => String(route.meta.title ?? '模块'))
const descriptions: Record<string, string> = {
  '/recognition': '上传、轮询、RESULT JSON 与 PREPROCESSED 导出；待完成真实接口验证。',
  '/annotation': '左侧前处理图片、右侧字段编辑、表格行关系与标准答案保存。',
  '/evaluation': 'JSON 对 JSON 精度评测、账票及字段选择、空值和校验指标。',
  '/reports': '离线 HTML、字段错误明细、标准答案快照与历史报告。',
  '/exceptions': '文件关联异常、零行表格、缺失 JSON、上传未知状态等。',
  '/settings': 'Scene、客户访问门禁、TLS 与本地工作区配置。'
}
</script>

<template>
  <section class="page-heading">
    <div><span class="eyebrow">MODULE PLACEHOLDER</span><h1>{{ heading }}</h1>
      <p>{{ descriptions[route.path] || '业务模块尚未开发' }}</p></div>
    <el-tag type="warning" effect="plain">等待业务开发</el-tag>
  </section>
  <div class="placeholder-card">
    <div class="placeholder-icon">⌑</div>
    <h2>基础架构已准备</h2>
    <p>本阶段只建立模块路由与页面入口，不展示虚构的真实识别、标注或评测数据。</p>
    <RouterLink class="back-link" to="/">返回工作台 →</RouterLink>
  </div>
</template>
