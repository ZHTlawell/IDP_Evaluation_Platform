import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

export default defineConfig({
  plugins: [vue()],
  server: {
    host: '127.0.0.1',
    port: Number(process.env.C_PLATFORM_VITE_PORT || 5173),
    strictPort: true,
    proxy: { '/api': process.env.C_PLATFORM_E2E_PROXY || 'http://127.0.0.1:8000' }
  },
  build: { outDir: 'dist' }
})
