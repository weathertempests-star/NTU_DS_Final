// 對真實後端（localhost:8000）的端到端測試；需先啟動 uvicorn
import { defineConfig } from '@playwright/test'
export default defineConfig({
  testDir: './e2e-real',
  timeout: 300000,
  expect: { timeout: 120000 },
  use: { baseURL: 'http://localhost:5198', viewport: { width: 1280, height: 900 } },
  webServer: {
    command: 'npx vite --port 5198 --strictPort --bypass-lock', // 使用者可能同時開著 npm run dev（Vite 8 的 command-lock）
    url: 'http://localhost:5198',
    reuseExistingServer: false,
  },
})
