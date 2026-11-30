import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'

// The backend does not enable CORS, so the browser never talks to it directly.
// The frontend calls same-origin "/api/..." and the Vite dev and preview servers
// forward those requests to the backend, removing the "/api" prefix.
// Point VITE_API_PROXY_TARGET at the backend (see .env.example).
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')
  const target = env.VITE_API_PROXY_TARGET || 'http://127.0.0.1:8000'

  const proxy = {
    '/api': {
      target,
      changeOrigin: true,
      rewrite: (path) => path.replace(/^\/api/, ''),
    },
  }

  return {
    plugins: [react()],
    server: { port: 5173, proxy },
    preview: { port: 4173, proxy },
  }
})
