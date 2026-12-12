import { defineConfig } from '@playwright/test'
export default defineConfig({
  testDir: './e2e',
  timeout: 30000,
  use: { baseURL: 'http://localhost:5199', viewport: { width: 1280, height: 900 } },
  webServer: {
    command: 'npx vite --mode mock --port 5199 --strictPort --bypass-lock', // 使用者可能同時開著 dev server（Vite 8 的 command-lock）
    url: 'http://localhost:5199',
    reuseExistingServer: false,
  },
})
