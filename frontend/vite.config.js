import react from '@vitejs/plugin-react'

export default {
  plugins: [react()],
  build: { outDir: '../money_manager/static', emptyOutDir: true, chunkSizeWarningLimit: 800 },
  server: { proxy: { '/api': 'http://127.0.0.1:8765' } },
}
