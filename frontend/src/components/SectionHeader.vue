<script setup lang="ts">
defineProps<{title:string;description?:string}>()
</script>
<template><div class="ui-section-heading"><div><h2>{{title}}</h2><p v-if="description">{{description}}</p></div><div class="section-header-actions"><slot/></div></div></template>
<style scoped>.section-header-actions{display:flex;align-items:center;gap:8px;flex-wrap:wrap}</style>
