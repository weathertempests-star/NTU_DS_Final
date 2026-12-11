// Vite 設定：/api 代理到後端；`--mode mock` 或 VITE_USE_MOCK=1 時改由內建 mock 中介層回應
// （--mode mock 不需設環境變數，Windows／Linux 都能用）
import { defineConfig, loadEnv } from 'vite'
import vue from '@vitejs/plugin-vue'
import { handle } from './mock/server.js'

function mockPlugin() {
  return {
    name: 'api-mock',
    configureServer(server) {
      server.middlewares.use('/api', (req, res) => {
        let raw = ''
        req.on('data', (c) => (raw += c))
        req.on('end', () => {
          const body = raw ? JSON.parse(raw) : null
          const { status, json } = handle(req.method, req.url, body)
          res.statusCode = status
          res.setHeader('Content-Type', 'application/json')
          setTimeout(() => res.end(JSON.stringify(json)), 60)
        })
      })
    },
  }
}

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')
  const useMock = mode === 'mock' || env.VITE_USE_MOCK === '1' || process.env.VITE_USE_MOCK === '1'
  return {
    plugins: [vue(), ...(useMock ? [mockPlugin()] : [])],
    server: {
      port: 5173,
      // API_TARGET 可改代理目標（例如 8000 已被別的後端佔用時），預設 localhost:8000
      proxy: useMock ? undefined : { '/api': process.env.API_TARGET || 'http://localhost:8000' },
    },
  }
})
