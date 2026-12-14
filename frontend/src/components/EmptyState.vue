<script setup lang="ts">
import AppIcon from './AppIcon.vue'
withDefaults(defineProps<{title?:string;description?:string;icon?:string}>(),{title:'暂无数据',description:'当前条件下没有可显示的记录',icon:'file'})
</script>
<template><div class="ui-empty"><div class="empty-icon"><AppIcon :name="icon" :size="24"/></div><strong>{{title}}</strong><p>{{description}}</p><slot/></div></template>
<style scoped>.ui-empty{display:flex;flex-direction:column;align-items:center;justify-content:center;padding:30px 14px;text-align:center;color:#334155}.empty-icon{display:grid;place-items:center;width:46px;height:46px;border-radius:12px;background:#f1f5f9;color:#64748b;margin-bottom:12px}.ui-empty strong{font-size:14px}.ui-empty p{font-size:12px;color:#64748b;margin:8px 0 14px}</style>
