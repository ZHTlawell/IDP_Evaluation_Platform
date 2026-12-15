import { createRouter, createWebHistory } from 'vue-router'

// Views are lazy-loaded so large annotation/report modules do not block the workspace shell.
const routes = [
  { path: '/datasets', name: 'datasets', component: () => import('../views/DatasetView.vue'), meta: { title: '测试集管理' } },
  { path: '/', name: 'dashboard', component: () => import('../views/dashboard/DashboardView.vue'), meta: { title: '工作台' } },
  { path: '/recognition', name: 'recognition', component: () => import('../views/recognition/RecognitionView.vue'), meta: { title: '识别任务' } },
  { path: '/recognition/debug', name: 'recognition-debug', component: () => import('../views/recognition/RecognitionDebugView.vue'), meta: { title: '识别调试' } },
  { path: '/annotation', name: 'annotation', component: () => import('../views/annotation/AnnotationView.vue'), meta: { title: '标准答案标注' } },
  { path: '/evaluation', name: 'evaluation', component: () => import('../views/evaluation/EvaluationView.vue'), meta: { title: '精度评测' } },
  { path: '/reports', name: 'reports', component: () => import('../views/reports/ReportsView.vue'), meta: { title: '历史报告' } },
  { path: '/quality', name: 'quality', component: () => import('../views/quality/QualityView.vue'), meta: { title: '质量分析' } },
  { path: '/exceptions', name: 'exceptions', component: () => import('../views/exceptions/ExceptionsView.vue'), meta: { title: '异常管理' } },
  { path: '/settings', name: 'settings', component: () => import('../views/settings/SettingsView.vue'), meta: { title: '系统配置' } },
  { path: '/logs', name: 'system-logs', component: () => import('../views/system/SystemLogsView.vue'), meta: { title: '运行日志' } },
  { path: '/:pathMatch(.*)*', redirect: '/' },
]

export default createRouter({ history: createWebHistory(), routes })
