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
  timeline: (id) => req('GET', '/timeline?' + qs({ entity_type: 'category', entity_id: id })),
  representatives: (id, year) =>
    req('GET', '/timeline/representatives?' + qs({ entity_type: 'category', entity_id: id, year, k: 5, n_candidates: 20 })),
  vertical: (seed_row, scope, scope_value) =>
    req('POST', '/vertical', { seed_row, scope, scope_value, k: 10, candidates: 30 }),
  relations: (seed_row, rows) => req('POST', '/llm/relations', { seed_row, rows }),
  shift: (entity_id, year, prev_rows, rows) => req('POST', '/llm/shift', { entity_id, year, prev_rows, rows }),
  parseQuery: (text) => req('POST', '/llm/parse-query', { text }),
  relatedWork: (seed_row, rows) => req('POST', '/llm/related-work', { seed_row, rows }),
}
