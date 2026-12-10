# WP7 前端

做了什麼：app/frontend/ 的 Vue 3 + Vite SPA（vue-router、pinia、vue-echarts）。入口頁、/timeline/category/:id、/vertical/:row 依契約實作；mock 為 vite 中介層（mock/server.js），VITE_USE_MOCK=1 啟用，否則 /api 代理到 localhost:8000。
指令（在 app/frontend/）：npm install；npm run dev（連後端）；npm run dev:mock；npm run build（通過）；npx playwright test（2 passed，埠 5199，自帶 mock server）。
截圖：app/frontend/e2e/screenshots/01~04。
已知問題：
- 尚未對真實後端驗證；重要性百分位顯示為「前 X%」。
- /vertical 的「同類別」範圍 scope_value 取種子第一個 label。
- 麵包屑以 URL query trail 保存，最多 8 層。
- 轉變強度圖的點擊以長條與年份按鈕兩種方式觸發。
需要主 agent：app/frontend/.gitignore 已排除 node_modules、dist；請確認 e2e 截圖是否要進 git。
