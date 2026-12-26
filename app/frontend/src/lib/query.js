// 搜尋條件的白話說明：把後端回傳的 QueryInfo（vector、filter JSON、eligible、k…）轉成一句話與條件標籤。
// 後端不改；filter 是 Qdrant 風格（and／or／not、labels match、v1_ts range），時間一律用 UTC（與後端 ts_years 相同）。
import { nameOf } from './categories.js'

// UTC 秒 → YYYY-MM-DD
export const fmtDate = (ts) => new Date(Number(ts) * 1000).toISOString().slice(0, 10)
const yearOf = (ts) => new Date(Number(ts) * 1000).getUTCFullYear()
const isYearStart = (ts) => Number(ts) === Date.UTC(yearOf(ts), 0, 1) / 1000

// v1_ts 的 range → 中文；整年區間 [1/1 Y, 1/1 Y+n) 寫成「Y 年」或「Y–Y' 年」
function describeRange(r) {
  if (r.gte != null && r.lt != null && isYearStart(r.gte) && isYearStart(r.lt) && r.lt > r.gte) {
    const a = yearOf(r.gte), b = yearOf(r.lt) - 1
    return a === b ? `${a} 年` : `${a}–${b} 年`
  }
  const lo = r.gte ?? r.gt, hi = r.lt ?? r.lte
  if (lo != null && hi != null) return `首次上傳於 ${fmtDate(lo)} 至 ${fmtDate(hi)}`
  if (r.lt != null) return `首次上傳早於 ${fmtDate(r.lt)}`
  if (r.lte != null) return `首次上傳不晚於 ${fmtDate(r.lte)}`
  if (r.gt != null) return `首次上傳晚於 ${fmtDate(r.gt)}`
  if (r.gte != null) return `首次上傳不早於 ${fmtDate(r.gte)}`
  return null
}

function leaf(field, cond, neg) {
  const pre = neg ? '排除 ' : ''
  if (cond && cond.match) {
    const m = cond.match
    const vals = m.value != null ? [m.value] : Array.isArray(m.any) ? m.any : []
    if (field === 'labels') {
      return { kind: 'label', neg, values: vals, text: pre + vals.join('／'), title: vals.map((v) => nameOf(v) || v).join('／') }
    }
    if (field === 'authors') return { kind: 'author', neg, values: vals, text: `${pre}作者 ${vals.join('／')}` }
    if (field === 'rows') return { kind: 'other', neg, rows: vals.length, text: `${pre}指定的 ${vals.length} 篇` }
    return { kind: 'other', neg, text: `${pre}${field} = ${vals.join('／')}` }
  }
  if (cond && cond.range && field === 'v1_ts') {
    const r = cond.range, t = describeRange(r)
    // dir：只有上界 = 比某時間早（前人研究）；只有下界 = 比某時間晚（後續研究）
    const dir = (r.lt ?? r.lte) != null && (r.gt ?? r.gte) == null ? 'before' : (r.gt ?? r.gte) != null && (r.lt ?? r.lte) == null ? 'after' : null
    if (t) return { kind: 'time', neg, dir, text: pre + t }
  }
  return { kind: 'other', neg, text: `${pre}${field} ${JSON.stringify(cond)}` }
}

function walk(f, out, neg) {
  if (!f || typeof f !== 'object') return
  if (Array.isArray(f)) { for (const x of f) walk(x, out, neg); return }
  for (const [key, v] of Object.entries(f)) {
    if (key === 'and' || key === 'must') walk(v, out, neg)
    else if (key === 'not' || key === 'must_not') walk(v, out, !neg)
    else if (key === 'or' || key === 'should') {
      const sub = []
      walk(v, sub, neg)
      if (sub.length) out.push({ kind: sub.every((t) => t.kind === 'label') ? 'label' : 'other', neg, text: sub.map((t) => t.text).join(' 或 '), title: sub.map((t) => t.title || t.text).join(' 或 ') })
    } else out.push(leaf(key, v, neg))
  }
}

// filter JSON → 條件標籤 [{ kind: 'label'|'time'|'other', text, title?, neg }]；`and` 攤平成並列標籤
export function describeFilter(filter) {
  const out = []
  walk(filter, out, false)
  return out
}

// 沒有給 purpose 時由 query 推斷：重心查詢 = 代表論文；種子查詢依時間方向分前後
export function inferPurpose(query) {
  if (['search', 'recommend'].includes(query?.purpose)) return query.purpose
  const v = String(query?.vector || '')
  if (v.startsWith('centroid')) return 'reps'
  if (v.startsWith('seed')) {
    const time = describeFilter(query.filter).find((t) => t.kind === 'time' && !t.neg && t.dir)
    if (time) return time.dir
  }
  return null
}

// 首次上傳年份的快速選項：[顯示文字, 起, 迄]
export const YEAR_RANGES = [['2020 年以後', 2020, null], ['2015–2019', 2015, 2019], ['2010–2014', 2010, 2014], ['2009 年以前', null, 2009]]

const ORDER = { scope: 0, label: 1, author: 1, time: 2, other: 3 }
export const fmtMs =(ms) => (ms == null ? '' : Number(ms) < 100 ? `${Number(ms).toFixed(1)} ms` : `${Math.round(ms)} ms`)

/**
 * QueryInfo → 白話句。
 * purpose：reps（代表論文）／before（前人研究）／after（後續研究）／search（文字搜尋）／recommend（依收藏推薦）；缺少時推斷，推斷不出就用通用句。
 * context（都可省略）：{ shown: 實際列出的篇數, rankBy: 'importance'|'similarity',
 *   authorName: 作者條件要顯示的姓名（filter 裡只有作者 ID）,
 *   importanceCoverage: 候選中有被引排名的比例（後端的 importance_coverage；0 時後端的重排退回相似度順序） }
 * 回傳 { purpose, tags, parts, text }；parts 是給元件逐段畫的片段：{ t } 文字、{ n } 數字、{ tags } 條件標籤。
 */
export function describeQuery(query, purpose = null, context = {}) {
  const ctx = context || {}
  const p = purpose || inferPurpose(query)
  let tags = describeFilter(query?.filter)
  if (ctx.authorName) tags = tags.map((t) => (t.kind === 'author' ? { ...t, text: `作者 ${ctx.authorName}`, title: t.values.join('／') } : t))
  const eligible = query?.eligible ?? null
  const cap = (n) => (n == null ? null : eligible != null ? Math.min(n, eligible) : n)
  const parts = []

  if (p === 'before' || p === 'after') {
    // 縱向查詢：沒有類別條件 = 全 arXiv；有的話寫成「只看 cs.CL」，和範圍切換按鈕同一套用詞
    if (!tags.some((t) => (t.kind === 'label' || t.kind === 'author') && !t.neg)) tags = [{ kind: 'scope', text: '全 arXiv', title: '不限類別' }, ...tags]
    else tags = tags.map((t) => ((t.kind === 'label' || t.kind === 'author') && !t.neg ? { ...t, text: '只看 ' + t.text } : t))
    // 範圍放前、時間放後（後端送出的順序是時間在前）
    tags = tags.map((t, i) => [t, i]).sort((x, y) => (ORDER[x[0].kind] ?? 3) - (ORDER[y[0].kind] ?? 3) || x[1] - y[1]).map((x) => x[0])
    const k = cap(ctx.shown ?? query?.requested_k ?? query?.k)
    parts.push({ t: '在 ' }, { tags }, { t: ' 的 ' }, { n: eligible }, { t: ' 篇中，取標題與種子最相似的 ' }, { n: k }, { t: ' 篇' })
  } else if (p === 'reps') {
    const k = cap(query?.k)
    parts.push({ t: '在 ' }, { tags }, { t: ' 的 ' }, { n: eligible }, { t: ' 篇中，取最接近當年主題重心的 ' }, { n: k }, { t: ' 篇，' })
    // 候選都沒有被引排名時，後端照相似度排（rerank_by_importance 缺值排最後、同分依相似度），不能寫成依被引排名
    parts.push({ t: ctx.rankBy === 'similarity' ? '依相似度排序' : ctx.importanceCoverage === 0 ? '依相似度排序（無被引排名）' : '再依被引排名排序' })
    if (ctx.shown != null && k != null && ctx.shown < k) parts.push({ t: '，列出前 ' }, { n: ctx.shown }, { t: ' 篇' })
  } else if (p === 'search') {
    // 文字搜尋：標題詞比對（容錯）與向量相似度兩份清單融合（後端 services/search.py）
    const k = cap(ctx.shown ?? query?.k)
    if (tags.length) parts.push({ t: '在 ' }, { tags }, { t: ' 的 ' })
    else parts.push({ t: '在全部 ' })
    const how = query?.mode === 'lexical' ? '標題詞比對（容錯）' : query?.mode === 'vector' ? '向量相似度' : '標題詞比對（容錯）與向量相似度'
    const prior = query?.citation_prior ? '並參考被引數' : ''
    parts.push({ n: eligible }, { t: ` 篇中，依${how}${prior}取前 ` }, { n: k }, { t: ' 篇' })
  } else if (p === 'recommend') {
    // 每篇收藏各查一次，名次合併；filter 裡的 not rows 是已收藏的論文（後端 services/recommend.py）
    if (!tags.some((t) => t.kind === 'label')) tags = [{ kind: 'scope', text: '全 arXiv', title: '不限類別' }, ...tags]
    tags = tags.map((t) => (t.rows ? { ...t, neg: false, text: `排除已收藏的 ${t.rows} 篇` } : t))
    parts.push({ t: '在 ' }, { tags }, { t: ' 的 ' }, { n: eligible }, { t: ' 篇中，以最近收藏的 ' }, { n: query?.seeds?.length ?? null })
    parts.push({ t: ' 篇各查一次標題最相似的論文，合併名次後取前 ' }, { n: cap(ctx.shown ?? query?.requested_k) }, { t: ' 篇' })
  } else {
    const k = cap(query?.requested_k ?? query?.k)
    if (tags.length) parts.push({ t: '在 ' }, { tags }, { t: ' 的 ' })
    else parts.push({ t: '在全部 ' })
    parts.push({ n: eligible }, { t: ' 篇中，取向量最相似的 ' }, { n: k }, { t: ' 篇' })
  }
  const text = parts.map((s) => (s.tags ? s.tags.map((t) => t.text).join('・') : 'n' in s ? (s.n == null ? '—' : Number(s.n).toLocaleString('en-US')) : s.t)).join('')
  return { purpose: p, tags, parts, text }
}
