// 顯示用的格式化工具
export const num = (n) => (n == null ? '—' : Number(n).toLocaleString('en-US'))
export const compact = (n) => (n >= 10000 ? (n / 1000).toFixed(n >= 100000 ? 0 : 1).replace(/\.0$/, '') + 'K' : num(n))

// 把作者欄位裡常見的 LaTeX 重音寫法轉成一般字元，例如 R\'emi → Rémi
const ACC = { "'": '́', '`': '̀', '^': '̂', '"': '̈', '~': '̃', c: '̧', v: '̌', u: '̆', H: '̋', k: '̨', '=': '̄', '.': '̇', r: '̊' }
const SPECIAL = { '\\l': 'ł', '\\L': 'Ł', '\\o': 'ø', '\\O': 'Ø', '\\ss': 'ß', '\\ae': 'æ', '\\AE': 'Æ', '\\aa': 'å', '\\AA': 'Å', '\\i': 'i', '\\j': 'j' }
export function detex(s) {
  if (!s || !s.includes('\\')) return s || ''
  let t = s.replace(/\\([lLoOij]|ss|ae|AE|aa|AA)(?![a-zA-Z])\s?/g, (m, k) => SPECIAL['\\' + k] ?? m)
  t = t.replace(/\{?\\(['`^"~=.]|[cvuHkr](?![a-zA-Z]))\s*\{?\\?([a-zA-Z])\}?\}?/g, (m, a, ch) => (ch + ACC[a]).normalize('NFC'))
  return t.replace(/[{}]/g, '')
}
// 作者太多時只顯示前幾位；括號裡的單位先拿掉
export function authorsShort(s, max = 4) {
  const clean = detex(s).replace(/\s*\([^)]*\)/g, '')
  const parts = clean.split(/,\s*(?:and\s+)?|\s+and\s+/).map((x) => x.trim()).filter(Boolean)
  return parts.length <= max ? parts.join('、') : parts.slice(0, max).join('、') + ` 等 ${parts.length} 人`
}
// 與種子的時間差，例如「早 2 年 10 個月」
export function gap(ts, seedTs) {
  const d = Math.abs(ts - seedTs) / 86400
  const dir = ts < seedTs ? '早' : '晚'
  if (d < 1) return `同一天`
  if (d < 31) return `${dir} ${Math.round(d)} 天`
  const months = Math.round(d / 30.44)
  if (months < 12) return `${dir} ${months} 個月`
  const y = Math.floor(months / 12), m = months % 12
  return m ? `${dir} ${y} 年 ${m} 個月` : `${dir} ${y} 年`
}
export const topPct = (p) => Math.max(1, Math.round((1 - p) * 100))
export const arxivUrl = (id) => `https://arxiv.org/abs/${id}`
// 第一作者的姓（圖上的短標籤用）；「Smith, J.」與「J. Smith」都取 Smith
export function firstAuthor(s) {
  const first = detex(s).replace(/\s*\([^)]*\)/g, '').split(/,\s*|\s+and\s+/)[0].trim()
  return first.split(/\s+/).at(-1) || '—'
}
