import { defineStore } from 'pinia'
import { ref } from 'vue'
import type { Health } from '../types/api'
import { apiGet } from '../api/client'

export const usePlatformStore = defineStore('platform', () => {
  const health = ref<Health | null>(null)
  const error = ref('')
  async function checkHealth() {
    try {
      health.value = await apiGet<Health>('/health')
      error.value = ''
    } catch (err) {
      health.value = null
      error.value = err instanceof Error ? err.message : '连接失败'
    }
  }
  return { health, error, checkHealth }
})
