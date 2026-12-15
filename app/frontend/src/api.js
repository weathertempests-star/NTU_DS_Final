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
export const api = {
  categories: (q = '') => req('GET', '/categories?' + qs({ q })),
  // text：用詞依據 'title'（預設，不帶參數，URL 與舊版相同）或 'title_abstract'
  timeline: (id, text = 'title') =>
    req('GET', '/timeline?' + qs({ entity_type: 'category', entity_id: id, ...(text !== 'title' ? { text } : {}) })),
  representatives: (id, year) =>
    req('GET', '/timeline/representatives?' + qs({ entity_type: 'category', entity_id: id, year, k: 5, n_candidates: 20 })),
  vertical: (seed_row, scope, scope_value) =>
    req('POST', '/vertical', { seed_row, scope, scope_value, k: 10, candidates: 30 }),
  relations: (seed_row, rows) => req('POST', '/llm/relations', { seed_row, rows }),
  // terms：/timeline 回傳的 shift.terms（{down, up}），只當提示詞；可為 null
  shift: (entity_id, year, prev_rows, rows, terms = null) => req('POST', '/llm/shift', { entity_id, year, prev_rows, rows, terms }),
  parseQuery: (text) => req('POST', '/llm/parse-query', { text }),
  // 文字搜尋：模糊標題比對 + filtered ANN（category、year_from、year_to 可省略）
  search: (text, { category = null, year_from = null, year_to = null, k = 20 } = {}) =>
    req('POST', '/search', { text, category, year_from, year_to, k }),
  relatedWork: (seed_row, rows) => req('POST', '/llm/related-work', { seed_row, rows }),
  // 兩段時間比較（batch2 契約 C1）
  compare: (id, a, b, text = 'title') =>
    req('GET', '/timeline/compare?' + qs({ entity_type: 'category', entity_id: id, a_from: a[0], a_to: a[1], b_from: b[0], b_to: b[1], ...(text !== 'title' ? { text } : {}) })),
  // OpenAlex 即時補抓（batch2 契約 C3）
  enrich: (rows, seed_row = null) => req('POST', '/openalex/enrich', { rows, seed_row }),
}
