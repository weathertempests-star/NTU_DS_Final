// Mock API：回傳格式嚴格依 docs/contracts/part-d.md；帳號與收藏在 accounts.js
import { accounts } from './accounts.js'
const imp = (c, p) => ({ cited_by_count: c, percentile: p, openalex_percentile: null, source: c == null ? 'none' : 'openalex' })
const mk = (row, title, labels, v1, c, p) => ({
  row, arxiv_id: `${v1.slice(2, 4)}${v1.slice(5, 7)}.0${String(row).slice(-3)}`, title,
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

// 作者（契約：/authors、/authors/{id}、/papers/{row}/authors）
const AUTHORS = [
  { id: 'A5086198262', name: 'Ada Author', count: 40, first_year: 2018, last_year: 2022, labels: ['cs.CL', 'cs.LG'] },
  { id: 'A200', name: 'Adam Example', count: 6, first_year: 2019, last_year: 2020, labels: ['cs.CV'] },
]

const CATEGORIES = [{ label: 'cs.CL', count: 52000 }, { label: 'cs.CV', count: 90000 }, { label: 'cs.LG', count: 120000 }]

export function handle(method, url, body, cookies = '') {
  const u = new URL(url, 'http://x')
  const p = u.pathname.replace(/^\/api/, '').replace(/^\//, '/')
  const q = u.searchParams
  const own = accounts(method, p, body, cookies, { papers: PAPERS, authors: AUTHORS, categories: CATEGORIES })
  if (own) return own
  if (p === '/health') return ok({ status: 'ok', n: 7, engine: 'exact', offline: true })
  if (p === '/categories') {
    const s = (q.get('q') || '').toLowerCase()
    return ok(CATEGORIES.filter((c) => c.label.toLowerCase().includes(s)))
  }
  if (p === '/authors') {
    const s = (q.get('q') || '').toLowerCase().split(/\s+/).filter(Boolean)
    return ok(AUTHORS.filter((a) => s.length && s.every((w) => a.name.toLowerCase().split(' ').some((t) => t.startsWith(w)))).slice(0, Number(q.get('limit') || 8)))
  }
  if (p.startsWith('/authors/')) { const a = AUTHORS.find((x) => x.id === p.slice(9)); return a ? ok(a) : { status: 404, json: { detail: 'unknown author' } } }
  if (/^\/papers\/\d+\/authors$/.test(p)) return ok([{ id: 'A5086198262', name: 'Ada Author', count: 40 }, { id: null, name: 'Bob Once', count: 1 }])
  if (p.startsWith('/papers/')) return PAPERS[p.slice(8)] ? ok(PAPERS[p.slice(8)]) : { status: 404, json: { detail: 'not_found' } }
  if (p === '/timeline') {
    const id = q.get('entity_id')
    if (q.get('entity_type') === 'author') {
      const a = AUTHORS.find((x) => x.id === id)
      if (!a) return { status: 404, json: { detail: 'unknown author' } }
      // 2020 年只有 3 篇（少於 5 篇）→ 沒有轉向程度，2021 年改和 2019 年比
      const SH = [null, { ratio: 1.2, p: 0.2, prev_year: 2018, level: 'stable' }, null,
        { ratio: 3.6, p: 0.002, prev_year: 2019, level: 'major', terms: { down: ['parsing'], up: ['language models'] } }, { ratio: 1.1, p: 0.4, prev_year: 2021, level: 'stable' }]
      return ok({
        entity: { type: 'author', id, label: a.name, count: a.count, dated: a.count, n_perm: 1000, min_papers: 5, compare_min_papers: 10, author: a, text: 'title', text_requested: 'title', abstract_status: null },
        years: YEARS.map((y, i) => ({ year: y, count: [6, 9, 3, 12, 10][i], incomplete: y === 2022,
          shift: SH[i] ? { obs: 0.2, null: 0.1, null_sd: 0.01, terms: { down: [], up: [] }, ...SH[i] } : null })),
        eras: [{ from: 2018, to: 2022, count: a.count, label: [], vs_prev: null }],
      })
    }
    // 契約 C1：shift 多 level 與 terms；另有 eras（分界 = 非 incomplete 的 major 年份，這裡是 2020）
    const LV = (r, pv) => (r >= 3 && pv <= 0.01 ? 'major' : r >= 1.5 && pv <= 0.05 ? 'moderate' : 'stable')
    const TERMS = [null, { down: ['recurrent'], up: ['transformer', 'attention'] }, { down: ['recurrent neural', 'lstm'], up: ['pre-trained', 'language models', 'bert'] },
      { down: ['bert'], up: ['prompt'] }, { down: [], up: ['large language'] }]
    // text=title_abstract（用詞依據：標題＋摘要）：2020 的 ↑ 多了只在摘要出現的 fine-tuning；cs.CV 模擬詞表未建立 → 退回標題
    const want = q.get('text') === 'title_abstract' ? 'title_abstract' : 'title'
    const missing = want === 'title_abstract' && id === 'cs.CV'
    const ta = want === 'title_abstract' && !missing
    const TA2020 = { down: ['recurrent neural', 'lstm'], up: ['pre-trained', 'language models', 'fine-tuning'] }
    const eras = [{ from: 2018, to: 2019, label: ['recurrent', 'attention'], vs_prev: null },
      { from: 2020, to: 2022, label: ['transformer', 'language models'], vs_prev: { down: ['recurrent', 'lstm'], up: ['transformer', 'language models'] } }]
    if (ta) { eras[1].label = ['transformer', 'fine-tuning']; eras.forEach((e) => (e.abstract_terms = e.from === 2020 ? ['fine-tuning'] : [])) }
    return ok({
      entity: { entity_type: 'category', entity_id: id, n_perm: 1000, text: ta ? 'title_abstract' : 'title', text_requested: want,
        abstract_status: want === 'title' ? null : missing ? 'missing' : 'ready' },
      years: YEARS.map((y, i) => {
        const ratio = [0, 1.6, 3.4, 0.8, 3.1][i], pv = [1, 0.04, 0.001, 0.3, 0.0004][i]
        const shift = i === 0 ? null : { obs: 0.2 + i * 0.05, null: 0.1, ratio, p: pv, prev_year: y - 1, null_sd: 0.01, level: LV(ratio, pv), terms: TERMS[i] }
        if (shift && ta) Object.assign(shift, { terms: y === 2020 ? TA2020 : TERMS[i], terms_title: TERMS[i], abstract_terms: y === 2020 ? ['fine-tuning'] : [] })
        return { year: y, count: 3000 + i * 900, incomplete: y === 2022, shift }
      }),
      eras,
    })
  }
  if (p === '/timeline/compare') {
    // 契約 C1：a_to < b_from、每段 ≥ 20 篇，否則 400；未知類別 404
    if (!['cs.CL', 'cs.CV', 'cs.LG'].includes(q.get('entity_id'))) return { status: 404, json: { detail: 'not_found' } }
    const [a0, a1, b0, b1] = ['a_from', 'a_to', 'b_from', 'b_to'].map((k) => Number(q.get(k)))
    const cnt = (f, t) => YEARS.reduce((s, y, i) => s + (y >= f && y <= t ? 3000 + i * 900 : 0), 0)
    if (!(a0 <= a1 && a1 < b0 && b0 <= b1) || cnt(a0, a1) < 20 || cnt(b0, b1) < 20) return { status: 400, json: { detail: 'invalid_periods' } }
    const terms = { down: ['recurrent', 'lstm', 'attention'], up: ['transformer', 'language models', 'pre-trained', 'prompt'] }
    const res = { a: { from: a0, to: a1, count: cnt(a0, a1) }, b: { from: b0, to: b1, count: cnt(b0, b1) }, terms }
    if (q.get('text') === 'title_abstract') {
      if (q.get('entity_id') === 'cs.CV') return { status: 409, json: { detail: 'abstract_terms_missing' } }
      return ok({ ...res, terms: { ...terms, up: [...terms.up, 'fine-tuning'] }, terms_title: terms, abstract_terms: ['fine-tuning'], text: 'title_abstract' })
    }
    return ok(res)
  }
  if (p === '/timeline/representatives') {
    const y = q.get('year')
    // cs.LG：同年同類別的引用資料還不到 9 成（契約 C3 百分位保護）→ 候選都只有被引次數、沒有百分位，後端退回相似度順序
    const noPct = q.get('entity_id') === 'cs.LG'
    const res = [400500, 400501, 400502, 400371].map((r, i) => ({ ...PAPERS[r], similarity: 0.82 - i * 0.05, semantic_rank: i + 1,
      ...(noPct ? { importance: { ...PAPERS[r].importance, percentile: null, group_coverage: 0.3 } } : {}) }))
    return ok({ query: qi(`centroid ${q.get('entity_id')} ${y}`, { and: [{ [q.get('entity_type') === 'author' ? 'authors' : 'labels']: { match: { value: q.get('entity_id') } } }] }, 3100), results: res, importance_coverage: noPct ? 0 : 0.75 })
  }
  if (p === '/vertical' && method === 'POST') {
    const seed = PAPERS[body.seed_row] || PAPERS[400371]
    const vr = (r, i, e) => ({ ...PAPERS[r], similarity: 0.78 - i * 0.06, evidence: e })
    // 與後端 build_filter 相同：時間條件在前；範圍為類別時再加 labels 條件
    const cat = body.scope === 'category' ? [{ labels: { match: { value: body.scope_value || seed.labels[0] } } }] : body.scope === 'author' ? [{ authors: { match: { value: body.scope_value } } }] : []
    const flt = { and: [{ v1_ts: { range: { lt: seed.v1_ts } } }, ...cat] }
    return ok({
      seed,
      before: { query: qi(`seed row ${seed.row}`, flt, 1800), results: [
        vr(400100, 0, { cites_seed: false, cited_by_seed: true }),
        vr(400101, 1, { cites_seed: false, cited_by_seed: null }),
        vr(400102, 2, { cites_seed: false, cited_by_seed: false })] },
      after: { query: { ...qi(`seed row ${seed.row}`, { and: [{ v1_ts: { range: { gt: seed.v1_ts } } }, ...cat] }, 2400), source: 'cache' }, results: [
        vr(400500, 0, { cites_seed: true, cited_by_seed: false }),
        vr(400501, 1, { cites_seed: null, cited_by_seed: null }),
        vr(400502, 2, { cites_seed: false, cited_by_seed: false })] },
    })
  }
  if (p === '/llm/relations') {
    const R = ['method_precursor', 'same_problem', 'extension', 'lexical_only']
    return ok({ results: body.rows.map((row, i) => ({ row, relation: R[i % 4], reason: `mock 理由 ${i + 1}` })), model: 'mock', source: 'live' })
  }
  if (p === '/llm/shift') {
    // 契約 C2：before 只引前一年、after 只引當年；cites 依 before → after → continuing 首次出現的順序編號
    const prev = (body.prev_rows || []).slice(0, 2), cur = (body.rows || []).filter((r) => !prev.includes(r)).slice(0, 2)
    const cited_rows = [...prev, ...cur]
    const year = body.year, prev_year = body.prev_year ?? body.year - 1
    const before = [{ point: '靜態詞向量（word2vec、GloVe）', cites: [1] }, { point: '以詞向量做下游任務', cites: [2] }]
    const after = [{ point: '上下文相關的語言模型表示', cites: [3] }, { point: '預訓練後再微調', cites: [4] }]
    const continuing = [{ point: '詞嵌入的應用仍持續', cites: [2] }]
    const headline = '從靜態詞向量轉向上下文表示'
    const line = (pts) => pts.map((x) => x.point + x.cites.map((n) => `[${n}]`).join('')).join('；')
    const summary = `${headline}\n${prev_year}：${line(before)}\n${year}：${line(after)}\n延續：${line(continuing)}`
    return ok({ headline, before, after, continuing, cited_rows, summary, prev_year, year, model: 'mock', source: 'live' })
  }
  if (p === '/llm/parse-query') {
    if (body.text.includes('故障')) return { status: 503, json: { detail: 'llm_unavailable' } }
    if (body.text.includes('忙碌')) return { status: 503, json: { detail: 'llm_rate_limited' } } // 暫時性錯誤：不可隱藏
    return ok({ entity_type: 'category', entity_id: 'cs.CL', year_from: 2018, year_to: 2022, query_text: body.text })
  }
  if (p === '/llm/related-work') {
    // 契約 C2：groups 與 references[].n 同一套編號；mock 把選取的論文前後對半分成兩組（只選 1 篇時只有一組）
    const n = body.rows.length, half = Math.ceil(n / 2)
    const range = (a, b) => Array.from({ length: Math.max(0, b - a) }, (_, i) => a + i + 1)
    const groups = [{ name: '詞向量方法', cites: range(0, half) }, { name: '後續延伸與應用', cites: range(half, n) }].filter((g) => g.cites.length)
    return ok({ paragraph: '詞向量方法 [1] 被後續研究延伸 [2]。（mock 草稿）', groups, references: body.rows.map((row, i) => ({ n: i + 1, row, citation: `${PAPERS[row]?.authors}. ${PAPERS[row]?.title}. arXiv:${PAPERS[row]?.arxiv_id}` })), model: 'mock', source: 'live' })
  }
  // 文字搜尋（模糊標題比對 + filtered ANN）：mock 只做「標題含任一詞」＋ 類別／年份 filter；"word" 拼成 "wrod" 會回報更正
  if (p === '/search' && method === 'POST') {
    const text = String(body?.text || '').trim()
    if (!text) return { status: 422, json: { detail: 'text must not be empty' } }
    const fixes = /\bwrod\b/i.test(text) ? [{ from: 'wrod', to: 'word' }] : []
    const words = text.toLowerCase().replace(/\bwrod\b/g, 'word').split(/\W+/).filter((w) => w.length > 2)
    const conds = []
    if (body.category) conds.push({ labels: { match: { value: body.category } } })
    const rng = {}
    if (body.year_from) rng.gte = Date.UTC(body.year_from, 0, 1) / 1000
    if (body.year_to) rng.lt = Date.UTC(body.year_to + 1, 0, 1) / 1000
    if (Object.keys(rng).length) conds.push({ v1_ts: { range: rng } })
    const elig = Object.values(PAPERS).filter((x) => (!body.category || x.labels.includes(body.category)) &&
      (rng.gte == null || x.v1_ts >= rng.gte) && (rng.lt == null || x.v1_ts < rng.lt))
    const hits = elig.filter((x) => words.some((w) => x.title.toLowerCase().includes(w))).slice(0, body.k || 20)
    return ok({
      query: { ...qi(`text: ${text} (anchor centroid of ${hits.length} title matches)`, conds.length ? { and: conds } : null, elig.length),
        purpose: 'search', text, mode: 'hybrid', vector_source: 'anchor', k: body.k || 20, engine: 'router/pca96', citation_prior: true,
        terms: words.map((w) => ({ token: w, prefix: false, variants: [{ word: w, sim: 1, df: 1 }] })), corrections: fixes },
      results: hits.map((x, i) => ({ ...x, abstract: undefined, score: 0.03 - i * 0.001, similarity: 0.8 - i * 0.05, lexical: 5 - i, lexical_rank: i + 1, vector_rank: i + 1, exact_title: false })),
    })
  }
  // 契約 C3：OpenAlex 即時補抓（/openalex/coverage 前端已不呼叫，不 mock）
  if (p === '/openalex/enrich' && method === 'POST') {
    const rows = body?.rows || []
    if (!rows.length || rows.length > 60) return { status: 422, json: { detail: 'rows must contain 1-60 items' } }
    if (rows.some((r) => !PAPERS[r]) || (body.seed_row != null && !PAPERS[body.seed_row])) return { status: 404, json: { detail: 'not_found' } }
    // 400102 原本沒有資料：補抓後有被引次數，但所在群組覆蓋率不足，所以沒有百分位
    const FILLED = { 400102: { ...imp(12, null), group_coverage: 0.42 } }
    return ok({
      importance: Object.fromEntries(rows.map((r) => [r, FILLED[r] ?? PAPERS[r].importance])),
      evidence: body.seed_row == null ? null : Object.fromEntries(rows.map((r) => [r, FILLED[r] ? { cites_seed: false, cited_by_seed: false } : { cites_seed: null, cited_by_seed: null }])),
      fetched: rows.filter((r) => FILLED[r]).length, offline: false,
    })
  }
  return { status: 404, json: { detail: 'not_found' } }
}
const ok = (json) => ({ status: 200, json })
