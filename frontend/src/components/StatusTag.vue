<script setup lang="ts">
import { computed } from 'vue'
const props=defineProps<{status:string;label?:string}>()
const labels:Record<string,string>={COMPLETED:'已完成',MOCK_COMPLETED:'模拟完成',EXPORTS_IMPORTED:'已导入结果',RUNNING:'处理中',IN_PROGRESS:'处理中',PENDING:'待执行',OPEN:'待确认',CONFIRMED:'已确认',RESOLVED:'已解决',FAILED:'失败',UNKNOWN:'未分类',UNANNOTATED:'未标注',ANNOTATED:'已标注',NOT_REQUIRED:'无需标注',CLASSIFIED:'已分类',IGNORED:'已忽略'}
const text=computed(()=>props.label??labels[props.status]??props.status)
const kind=computed(()=>['COMPLETED','MOCK_COMPLETED','EXPORTS_IMPORTED','RESOLVED','ANNOTATED','CLASSIFIED'].includes(props.status)?'success':['FAILED','UNKNOWN'].includes(props.status)?'danger':['RUNNING','IN_PROGRESS'].includes(props.status)?'primary':['OPEN','PENDING','UNANNOTATED'].includes(props.status)?'warning':'info')
</script>
<template><el-tag :type="kind" size="small" effect="light">{{text}}</el-tag></template>
