// API 封裝：所有請求走 /api（dev 由 Vite 代理或 mock 回應）
export class ApiError extends Error {
  constructor(status, detail) { super(detail); this.status = status; this.detail = detail }
}
async function req(method, path, body) {
  const r = await fetch('/api' + path, {
    method,
    headers: body ? { 'Content-Type': 'application/json' } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  })
  const j = await r.json().catch(() => ({}))
  if (!r.ok) throw new ApiError(r.status, j.detail || r.statusText)
  return j
}
const qs = (o) => new URLSearchParams(o).toString()
// 文字搜尋失敗時給使用者看的原因（404：後端是加入搜尋功能前啟動的舊行程；503：標題索引未建）
export function searchErrorText(e) {
  if (e?.status === 404) return '後端沒有論文搜尋 API（/api/search）：目前執行的後端可能是更新前啟動的舊版本，請重新啟動 uvicorn。'
  if (e?.status === 503 && e?.detail === 'search_index_missing') return '尚未建立標題索引：請在後端執行 python -m app.backend.scripts.build_title_index（全量約 1 分鐘）。'
  return '論文搜尋暫時失敗：' + (e?.detail || String(e))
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
}
