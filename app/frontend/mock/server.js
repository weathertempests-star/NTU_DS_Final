// Mock API：回傳格式嚴格依 docs/contracts/part-d.md
const imp = (c, p) => ({ cited_by_count: c, percentile: p, openalex_percentile: null, source: c == null ? 'none' : 'openalex' })
const mk = (row, title, labels, v1, c, p) => ({
  row, arxiv_id: `13${String(row).slice(-2)}.${String(row).slice(0, 4)}`, title,
  authors: 'A. Author, B. Author', labels, v1, v1_ts: Date.parse(v1) / 1000,
  abstract: `${title} 的摘要（mock 資料）。`, importance: imp(c, p),
})
const PAPERS = {
  400371: mk(400371, 'Efficient Estimation of Word Representations in Vector Space', ['cs.CL'], '2013-01-16', 45484, 0.999),
  400100: mk(400100, 'A Neural Probabilistic Language Model Revisited', ['cs.CL'], '2012-06-01', 1200, 0.95),
  400101: mk(400101, 'Distributed Representations of Words and Phrases', ['cs.CL'], '2012-02-10', 300, 0.8),
  400102: mk(400102, 'Word Vector Titles Only Match', ['cs.IR'], '2012-09-10', null, null),
  400500: mk(400500, 'GloVe-style Global Vectors', ['cs.CL'], '2014-04-03', 22000, 0.99),
  400501: mk(400501, 'Contextual Embeddings from Language Models', ['cs.CL'], '2015-05-05', 9000, 0.97),
  400502: mk(400502, 'A Survey of Embedding Applications', ['cs.CL'], '2016-01-05', 50, 0.4),
}
const ids = (a) => a.map((r) => PAPERS[r])
const qi = (vector, flt, el) => ({ vector, filter: flt, eligible: el, k: 10, engine: 'exact', latency_ms: 42.5, source: 'live' })
const YEARS = [2018, 2019, 2020, 2021, 2022]

export function handle(method, url, body) {
  const u = new URL(url, 'http://x')
  const p = u.pathname.replace(/^\/api/, '').replace(/^\//, '/')
  const q = u.searchParams
  if (p === '/health') return ok({ status: 'ok', n: 7, engine: 'exact', offline: true })
  if (p === '/categories') {
    const all = [{ label: 'cs.CL', count: 52000 }, { label: 'cs.CV', count: 90000 }, { label: 'cs.LG', count: 120000 }]
    const s = (q.get('q') || '').toLowerCase()
    return ok(all.filter((c) => c.label.toLowerCase().includes(s)))
  }
  if (p.startsWith('/papers/')) return PAPERS[p.slice(8)] ? ok(PAPERS[p.slice(8)]) : { status: 404, json: { detail: 'not_found' } }
  if (p === '/timeline') {
    const id = q.get('entity_id')
    return ok({
      entity: { entity_type: 'category', entity_id: id },
      years: YEARS.map((y, i) => ({
        year: y, count: 3000 + i * 900, incomplete: y === 2022,
        shift: i === 0 ? null : { obs: 0.2 + i * 0.05, null: 0.1, ratio: [0, 1.4, 2.3, 0.8, 3.1][i], p: [1, 0.04, 0.001, 0.3, 0.0004][i], prev_year: y - 1 },
      })),
    })
  }
  if (p === '/timeline/representatives') {
    const y = q.get('year')
    const res = [400500, 400501, 400502, 400371].map((r, i) => ({ ...PAPERS[r], similarity: 0.82 - i * 0.05, semantic_rank: i + 1 }))
    return ok({ query: qi(`centroid ${q.get('entity_id')} ${y}`, { and: [{ labels: { match: { value: q.get('entity_id') } } }] }, 3100), results: res, importance_coverage: 0.75 })
  }
  if (p === '/vertical' && method === 'POST') {
    const seed = PAPERS[body.seed_row] || PAPERS[400371]
    const vr = (r, i, e) => ({ ...PAPERS[r], similarity: 0.78 - i * 0.06, evidence: e })
    const flt = { and: [{ v1_ts: { range: { lt: seed.v1_ts } } }] }
    return ok({
      seed,
      before: { query: qi(`seed row ${seed.row}`, flt, 1800), results: [
        vr(400100, 0, { cites_seed: false, cited_by_seed: true }),
        vr(400101, 1, { cites_seed: false, cited_by_seed: null }),
        vr(400102, 2, { cites_seed: false, cited_by_seed: false })] },
      after: { query: { ...qi(`seed row ${seed.row}`, { and: [{ v1_ts: { range: { gt: seed.v1_ts } } }] }, 2400), source: 'cache' }, results: [
        vr(400500, 0, { cites_seed: true, cited_by_seed: false }),
        vr(400501, 1, { cites_seed: null, cited_by_seed: null }),
        vr(400502, 2, { cites_seed: false, cited_by_seed: false })] },
    })
  }
  if (p === '/llm/relations') {
    const R = ['method_precursor', 'same_problem', 'extension', 'lexical_only']
    return ok({ results: body.rows.map((row, i) => ({ row, relation: R[i % 4], reason: `mock 理由 ${i + 1}` })), model: 'mock', source: 'live' })
  }
  if (p === '/llm/shift') return ok({ summary: '此年度研究重心由靜態詞向量轉向上下文表示 [1][2]。', cited_rows: [400500, 400501], model: 'mock', source: 'live' })
  if (p === '/llm/parse-query') {
    if (body.text.includes('故障')) return { status: 503, json: { detail: 'llm_unavailable' } }
    return ok({ entity_type: 'category', entity_id: 'cs.CL', year_from: 2018, year_to: 2022, query_text: body.text })
  }
  if (p === '/llm/related-work') return ok({ paragraph: '詞向量方法 [1] 被後續研究延伸 [2]。（mock 草稿）', references: body.rows.map((row, i) => ({ n: i + 1, row, citation: `${PAPERS[row]?.authors}. ${PAPERS[row]?.title}. arXiv:${PAPERS[row]?.arxiv_id}` })) })
  return { status: 404, json: { detail: 'not_found' } }
}
const ok = (json) => ({ status: 200, json })
