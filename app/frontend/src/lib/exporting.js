// 匯出與匯入：BibTeX（給 LaTeX、Zotero 用）、JSON（備份，可再匯入）、從文字裡找出 arXiv 編號
import { UserError } from '../api.js'

const plain = (s) => s.normalize('NFKD').replace(/\\[`'^"~=.cvuHkr]|[{}\\$]/g, '').replace(/[^\p{L}\p{N}]+/gu, ' ').trim()
const ascii = (s) => plain(s).replace(/[^A-Za-z0-9 ]/g, '')
// 作者欄位「A. Smith, B. Lee and C. Wu」→ ['A. Smith', 'B. Lee', 'C. Wu']；括號裡的單位拿掉，LaTeX 重音保留（BibTeX 看得懂）
function authorList(s) {
  let t = String(s || '')
  for (let p; (p = t.replace(/\s*\([^()]*\)/g, '')) !== t;) t = p // 括號可能有兩層
  return t.split(/\s*,\s*(?:and\s+)?|\s+and\s+/).map((x) => x.trim()).filter(Boolean)
}
const STOP = new Set(['a', 'an', 'the', 'on', 'of', 'in', 'for', 'to', 'and', 'with', 'from', 'by', 'is', 'are'])
// 引用鍵：第一作者的姓＋年份＋標題第一個實詞，例如 mikolov2013efficient；重複時加 a、b…
function citeKey(p, used) {
  const last = ascii(authorList(p.authors)[0] || 'anon').split(' ').at(-1) || 'anon'
  const word = ascii(p.title).toLowerCase().split(' ').find((w) => w && !STOP.has(w)) || ''
  const base = (last + String(p.v1 || '').slice(0, 4) + word).toLowerCase()
  let key = base
  for (let i = 0; used.has(key); i++) key = base + (i < 26 ? String.fromCharCode(97 + i) : i)
  used.add(key)
  return key
}
const esc = (s) => String(s).replace(/(?<!\\)([&%#])/g, '\\$1')
export function bibtex(papers) {
  const used = new Set()
  return papers.map((p) => {
    const fields = [
      ['title', `{${esc(p.title)}}`], ['author', esc(authorList(p.authors).join(' and '))], ['year', String(p.v1 || '').slice(0, 4)],
      ['eprint', p.arxiv_id], ['archivePrefix', 'arXiv'], ['primaryClass', p.labels?.[0]], ['doi', p.doi], ['url', `https://arxiv.org/abs/${p.arxiv_id}`],
    ].filter(([, v]) => v)
    return `@misc{${citeKey(p, used)},\n${fields.map(([k, v]) => `  ${k.padEnd(13)} = {${v}}`).join(',\n')}\n}\n`
  }).join('\n')
}

// 從貼上的文字（編號、網址、BibTeX）找出 arXiv 編號：去掉版本號、舊編號的子類別（math.GT/0309136 → math/0309136）與重複
const ARCHIVES = 'acc-phys|adap-org|alg-geom|ao-sci|astro-ph|atom-ph|bayes-an|chao-dyn|chem-ph|cmp-lg|comp-gas|cond-mat|cs|dg-ga|funct-an|gr-qc|hep-(?:ex|lat|ph|th)|math(?:-ph)?|mtrl-th|nlin|nucl-(?:ex|th)|patt-sol|physics|plasm-ph|q-alg|q-bio|quant-ph|solv-int|supr-con'
const ARXIV_ID = new RegExp(`(?<!\\d|\\d\\.)(\\d{2}(?:0[1-9]|1[0-2])\\.\\d{4,5})(?!\\d)|(?<![\\w-])(${ARCHIVES})(?:\\.[A-Z]{2})?/(\\d{7})(?!\\d)`, 'g')
export const arxivIds = (text) => [...new Set([...String(text).matchAll(ARXIV_ID)].map((m) => m[1] ?? `${m[2]}/${m[3]}`))]

// 複製到剪貼簿，回傳是否成功；瀏覽器不允許時（例如非 https 的網址）回 false
export async function copyText(text) {
  try { await navigator.clipboard.writeText(text); return true } catch (e) { return false }
}
export function download(name, text, type) {
  const a = document.createElement('a')
  a.href = URL.createObjectURL(new Blob([text], { type: `${type};charset=utf-8` }))
  a.download = name
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 1000)
}
export const stamp = () => new Date().toLocaleDateString('sv') // 2026-12-24

const FORMAT = 'research-timeline-library'
export const toJson = (data) => JSON.stringify({ format: FORMAT, version: 1, exported_at: new Date().toISOString(), ...data }, null, 2)
// 讀回匯出檔；不是這裡匯出的檔案 throw UserError
export function fromJson(text) {
  let d = null
  try { d = JSON.parse(text) } catch (e) { /* 下面一起處理 */ }
  if (d?.format !== FORMAT || !Array.isArray(d.items) || !Array.isArray(d.lists)) throw new UserError('這不是從收藏匯出的 JSON 檔。')
  const KINDS = ['paper', 'author', 'category', 'search']
  return {
    lists: d.lists.filter((n) => typeof n === 'string' && n.trim()),
    items: d.items.filter((i) => i && KINDS.includes(i.kind) && typeof i.key === 'string' && i.key).map((i) => ({
      kind: i.kind, key: i.key, row: Number.isInteger(i.row) ? i.row : null, label: typeof i.label === 'string' ? i.label : i.key,
      note: typeof i.note === 'string' ? i.note : '', saved_at: Number.isFinite(i.saved_at) && i.saved_at >= 0 ? Math.floor(i.saved_at) : null,
      lists: Array.isArray(i.lists) ? i.lists.filter((n) => typeof n === 'string' && n.trim()) : [],
    })),
  }
}
