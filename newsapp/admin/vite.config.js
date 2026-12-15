import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// Served by the FastAPI backend at /admin, so the API is same-origin (no CORS needed).
export default defineConfig({
  plugins: [react()],
  base: '/admin/',
  server: { proxy: { '/api': 'http://127.0.0.1:8000' } },
})
