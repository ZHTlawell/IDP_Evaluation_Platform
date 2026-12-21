<script setup lang="ts">
import { computed } from 'vue'
const props = withDefaults(defineProps<{name:string;size?:number}>(),{size:18})
const paths:Record<string,string> = {
 dashboard:'M3 3h8v8H3z M13 3h8v5h-8z M13 10h8v11h-8z M3 13h8v8H3z',
 database:'M4 5c0-2 16-2 16 0s-16 2-16 0z M4 5v7c0 2 16 2 16 0V5 M4 12v7c0 2 16 2 16 0v-7',
 scan:'M4 9V5a1 1 0 0 1 1-1h4 M15 4h4a1 1 0 0 1 1 1v4 M20 15v4a1 1 0 0 1-1 1h-4 M9 20H5a1 1 0 0 1-1-1v-4 M4 12h16',
 edit:'M6 3h9l4 4v14H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2z M14 3v5h5 M8 14h8 M8 18h6 M8 10h4',
 chart:'M4 20V5 M4 20h17 M8 16l4-5 4 2 4-7',
 reports:'M6 3h9l4 4v14H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2z M14 3v5h5 M8 13h8 M8 17h8',
 quality:'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z M12 7v5l4 2',
 alert:'M12 3 2 21h20L12 3z M12 9v5 M12 17h.01',
 settings:'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z M12 8v4 M12 16h.01',
 panel:'M3 4h18v16H3z M9 4v16',
 menu:'M4 7h16 M4 12h16 M4 17h16',
 close:'M5 5l14 14 M19 5L5 19',
 chevron:'M9 18l6-6-6-6',
 chevronDown:'m6 9 6 6 6-6',
 arrow:'M5 12h14 M13 6l6 6-6 6',
 refresh:'M20 11a8 8 0 0 0-14-5L4 8 M4 4v4h4 M4 13a8 8 0 0 0 14 5l2-2 M20 20v-4h-4',
 file:'M6 3h9l4 4v14H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2z M14 3v5h5',
 check:'M4 12l5 5L20 6',
 search:'M11 19a8 8 0 1 0 0-16 8 8 0 0 0 0 16z M17 17l5 5',
 folder:'M3 7V5h7l2 3h9v12H3z',
 download:'M12 3v12 M7 10l5 5 5-5 M4 16v5h16v-5'
}
const d=computed(()=>paths[props.name] ?? paths.file)
</script>
<template><svg :width="size" :height="size" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path :d="d"/></svg></template>