// API 封裝：所有請求走 /api（dev 由 Vite 代理或 mock 回應）
// 錯誤的 detail 有三種：字串代碼（既有端點）；{ code, message, field }（帳號與收藏，message 可直接顯示）；
// 陣列（FastAPI 的參數檢查）。統一成 detail = 代碼或說明字串、message = 可顯示的文字、field = 出錯的欄位
export class ApiError extends Error {
  constructor(status, detail) {
    const own = detail && typeof detail === 'object' && !Array.isArray(detail) ? detail : null
    const text = own ? own.code : Array.isArray(detail) ? detail.map((d) => d.msg).join('；') : detail
    super(own?.message || text)
    this.status = status; this.detail = text; this.field = own?.field ?? null
  }
}
export class UserError extends Error {} // 前端自己檢查出的問題，message 可直接顯示
const UNREACHABLE = '無法連線到後端，請確認後端已啟動。'
// 帳號與收藏的錯誤訊息：前端或後端有給說明就用，否則是連線或伺服器問題
export function errorText(e) {
  if (e instanceof UserError) return e.message
  if (!(e instanceof ApiError) || e.detail === 'unreachable') return UNREACHABLE
  if (e.status === 404 && e.detail === 'Not Found') return '目前執行的後端沒有帳號功能，請重新啟動 uvicorn。'
  return e.status >= 500 ? '後端發生錯誤，請稍後再試。' : e.message
}
// 逾時：後端剛啟動時，第一次搜尋約需 1 分鐘，所以查詢等 2 分鐘；LLM 由後端自己限時，這裡放寬到 5 分鐘
async function req(method, path, body, extra) {
  const r = await fetch('/api' + path, {
    method,
    headers: body ? { 'Content-Type': 'application/json' } : undefined,
    body: body ? JSON.stringify(body) : undefined,
    signal: AbortSignal.timeout(path.startsWith('/llm/') ? 300000 : 120000),
    ...extra,
  })
  if (r.ok) return r.json()
  const detail = (await r.json().catch(() => null))?.detail
  // 後端沒開時，前端的代理伺服器回 502、沒有內容；後端自己的 502 一定有 detail
  throw new ApiError(r.status, detail || ([502, 504].includes(r.status) ? 'unreachable' : r.statusText))
}
// 帳號與收藏：修改依序送出，一個請求卡住會擋住後面的，所以 30 秒逾時；keepalive 讓剛送出的修改在關掉分頁後仍會完成（內容限 64 KB）
const own = (method, path, body) => req(method, path, body, { signal: AbortSignal.timeout(30000), keepalive: method !== 'GET' && JSON.stringify(body ?? '').length < 20000 })
const qs = (o) => new URLSearchParams(o).toString()
// 文字搜尋失敗時給使用者看的原因（404：後端是加入搜尋功能前啟動的舊行程；503：標題索引未建）
export function searchErrorText(e) {
  if (e?.status === 404) return '後端沒有論文搜尋 API（/api/search）：目前執行的後端可能是更新前啟動的舊版本，請重新啟動 uvicorn。'
  if (e?.status === 503 && e?.detail === 'search_index_missing') return '尚未建立標題索引：請在後端執行 python -m app.backend.scripts.build_title_index（全量約 1 分鐘）。'
  if (e?.name === 'TimeoutError') return '搜尋等了 2 分鐘沒有回應，請重試，或重新啟動後端。'
  if (!(e instanceof ApiError) || e.detail === 'unreachable') return UNREACHABLE
  return '論文搜尋暫時失敗：' + e.detail
}
export const api = {
  categories: (q = '') => req('GET', '/categories?' + qs({ q })),
  // 作者：姓名搜尋、單一作者、某篇論文的作者清單（沒有作者索引時後端回 503）
  authors: (q, limit = 8) => req('GET', '/authors?' + qs({ q, limit })),
  author: (id) => req('GET', '/authors/' + encodeURIComponent(id)),
  paperAuthors: (row) => req('GET', `/papers/${row}/authors`),
  paper: (row) => req('GET', `/papers/${row}`),
  // type：'category'（id 是類別代碼）或 'author'（id 是作者 ID）
  // text：用詞依據 'title'（預設，不帶參數，URL 與舊版相同）或 'title_abstract'
  timeline: (type, id, text = 'title') =>
    req('GET', '/timeline?' + qs({ entity_type: type, entity_id: id, ...(text !== 'title' ? { text } : {}) })),
  representatives: (type, id, year) =>
    req('GET', '/timeline/representatives?' + qs({ entity_type: type, entity_id: id, year, k: 5, n_candidates: 20 })),
  vertical: (seed_row, scope, scope_value) =>
    req('POST', '/vertical', { seed_row, scope, scope_value, k: 10, candidates: 30 }),
  relations: (seed_row, rows) => req('POST', '/llm/relations', { seed_row, rows }),
  // terms：/timeline 回傳的 shift.terms（{down, up}），只當提示詞；可為 null
  shift: (type, entity_id, year, prev_rows, rows, terms = null) =>
    req('POST', '/llm/shift', { ...(type === 'author' ? { entity_type: 'author' } : {}), entity_id, year, prev_rows, rows, terms }),
  parseQuery: (text) => req('POST', '/llm/parse-query', { text }),
  // 文字搜尋：模糊標題比對 + filtered ANN（category、year_from、year_to 可省略）
  search: (text, { category = null, year_from = null, year_to = null, k = 20 } = {}) =>
    req('POST', '/search', { text, category, year_from, year_to, k }),
  relatedWork: (seed_row, rows) => req('POST', '/llm/related-work', { seed_row, rows }),
  // 兩段時間比較（batch2 契約 C1）
  compare: (type, id, a, b, text = 'title') =>
    req('GET', '/timeline/compare?' + qs({ entity_type: type, entity_id: id, a_from: a[0], a_to: a[1], b_from: b[0], b_to: b[1], ...(text !== 'title' ? { text } : {}) })),
  // OpenAlex 即時補抓（batch2 契約 C3）
  enrich: (rows, seed_row = null) => req('POST', '/openalex/enrich', { rows, seed_row }),
  // 帳號（登入狀態在 HttpOnly cookie，這裡拿不到也不需要處理）
  me: () => own('GET', '/auth/me'),
  register: (body) => own('POST', '/auth/register', body),
  login: (body) => own('POST', '/auth/login', body),
  logout: () => own('POST', '/auth/logout'),
  recover: (body) => own('POST', '/auth/recover', body),
  updateProfile: (display_name) => own('PATCH', '/auth/me', { display_name }),
  changePassword: (current_password, new_password) => own('POST', '/auth/password', { current_password, new_password }),
  renewRecoveryCode: (password) => own('POST', '/auth/recovery-code', { password }),
  sessions: () => own('GET', '/auth/sessions'),
  revokeSession: (id) => own('DELETE', `/auth/sessions/${id}`),
  revokeOthers: () => own('DELETE', '/auth/sessions'),
  deleteAccount: (password) => own('POST', '/auth/delete', { password }),
  // 收藏（需登入；訪客的收藏由 lib/library.js 存在瀏覽器）
  library: () => own('GET', '/library'),
  putItem: (item) => own('PUT', '/library/items', item),
  removeItems: (items) => own('POST', '/library/items/remove', { items }),
  createList: (name) => own('POST', '/library/lists', { name }),
  renameList: (id, name) => own('PATCH', `/library/lists/${id}`, { name }),
  deleteList: (id) => own('DELETE', `/library/lists/${id}`),
  assignList: (id, items, add) => own('POST', `/library/lists/${id}/items`, { items, add }),
  importLibrary: (data) => own('POST', '/library/import', data),
  // 收藏項目的顯示內容與推薦論文，訪客也能用
  resolve: (items) => own('POST', '/saved/resolve', { items }),
  recommend: (seeds, exclude, { category = null, year_from = null, year_to = null, k = 20 } = {}) =>
    req('POST', '/saved/recommend', { seeds, exclude, category, year_from, year_to, k }),
}
