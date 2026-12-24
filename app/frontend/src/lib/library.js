// 收藏：論文、作者、類別、搜尋條件，可加筆記、分到清單。
// 訪客存在 localStorage，登入後存在帳號；兩邊格式相同，畫面不必區分。
//   items：[{ kind, key, row, label, note, saved_at, lists: [清單 id] }]，最近收藏的在前
//   lists：[{ id, name, created_at }]
// kind／key 的規則見 app/backend/accounts/library.py（論文的 key 是 arXiv ID，row 只是提示）。
import { reactive, computed, ref, watch } from 'vue'
import { api, errorText, UserError } from '../api.js'
import { account, loadMe, setUser } from './account.js'
import { notice, notify } from './notice.js'

const KEY = 'library.v1'
// 上限與後端 accounts/library.py 相同，訪客收藏才能完整併入帳號
const MAX_ITEMS = 5000, MAX_LISTS = 100, NAME_MAX = 40
export const NOTE_MAX = 2000
const FULL = `收藏最多 ${MAX_ITEMS.toLocaleString('en-US')} 筆，請先移除一些。`
const SWITCHED = '登入狀態剛改變，請再試一次。'

export const library = reactive({ items: [], lists: [], state: 'loading' }) // state：loading | ready | error
const idOf = (kind, key) => `${kind}|${key}`
const index = computed(() => new Map(library.items.map((i) => [idOf(i.kind, i.key), i])))
export const savedItem = (kind, key) => index.value.get(idOf(kind, key)) ?? null
export const ofKind = (kind) => library.items.filter((i) => i.kind === kind)
export const listName = (id) => library.lists.find((l) => l.id === id)?.name ?? ''
const refOf = (i) => ({ kind: i.kind, key: i.key, row: i.row ?? null })
export const paperItem = (p) => ({ kind: 'paper', key: p.arxiv_id, row: p.row, label: p.title })
// 收藏項目對應的頁面；data 是 contentOf 的內容，有的話用它的列號（資料換過時列號會變）
export function linkOf(item, data = null) {
  if (item.kind === 'paper') { const row = data?.row ?? item.row; return row == null ? null : `/vertical/${row}` }
  if (item.kind !== 'search') return `/timeline/${item.kind}/${item.key}`
  return { path: '/search', query: Object.fromEntries(Object.entries(parseSearch(item.key)).filter(([, v]) => v)) }
}

// 搜尋條件的 key：[文字, 類別, 起始年, 結束年]，與後端 search_key 相同
export const searchKey = ({ q, cat, from, to }) => JSON.stringify([String(q).split(/\s+/).filter(Boolean).join(' '), cat || null, from || null, to || null])
export function parseSearch(key) {
  try { const [q, cat, from, to] = JSON.parse(key); return { q, cat, from, to } } catch (e) { return { q: key, cat: null, from: null, to: null } }
}
export const searchLabel = (s) => [s.q, s.cat, s.from || s.to ? `${s.from ?? ''}–${s.to ?? ''}` : ''].filter(Boolean).join('・')

// ---------------------------------------------------------------- 訪客的收藏（localStorage）

function readGuest() {
  try {
    const d = JSON.parse(localStorage.getItem(KEY))
    return { items: Array.isArray(d?.items) ? d.items : [], lists: Array.isArray(d?.lists) ? d.lists : [] }
  } catch (e) { return { items: [], lists: [] } }
}
export const guestCount = ref(readGuest().items.length) // 登入頁與收藏頁用來問要不要併入
let storageFailed = false
function writeGuest(d) {
  try {
    if (d.items.length || d.lists.length) localStorage.setItem(KEY, JSON.stringify(d)); else localStorage.removeItem(KEY)
  } catch (e) {
    if (!storageFailed) notify('瀏覽器不允許儲存，收藏只保留到關閉這一頁。', { bad: true })
    storageFailed = true
  }
  guestCount.value = d.items.length
}
export function clearGuest() { writeGuest({ items: [], lists: [] }) }

// 匯出與併入用的格式：清單寫名稱，不寫只在這份收藏裡有意義的 id
export function portable({ items, lists } = library) {
  const names = Object.fromEntries(lists.map((l) => [l.id, l.name]))
  return {
    lists: lists.map((l) => l.name),
    items: items.map((i) => ({ kind: i.kind, key: i.key, row: i.row ?? null, label: i.label, note: i.note || '', saved_at: i.saved_at, lists: (i.lists ?? []).map((x) => names[x]).filter(Boolean) })),
  }
}

// ---------------------------------------------------------------- 載入

const sortItems = () => library.items.sort((a, b) => b.saved_at - a.saved_at)
const sortLists = () => library.lists.sort((a, b) => a.name.localeCompare(b.name, 'zh-Hant'))
function show(d) { Object.assign(library, { items: d.items, lists: d.lists, state: 'ready' }); sortItems(); sortLists() }

const who = () => account.user?.username ?? null // 等待回應時可能已登出或換帳號，回來後要再比對一次
let loadedAt = 0
let queue = Promise.resolve() // 修改依序送出
let edits = 0 // 每次修改加一；載入期間又改過的話，拿到的內容已過時
export async function loadLibrary() {
  if (!account.user) {
    show(readGuest())
    return
  }
  const me = who(), n = edits
  try {
    await queue
    const d = await api.library()
    if (who() !== me) return
    if (edits !== n) return loadLibrary()
    show(d)
    loadedAt = Date.now()
  } catch (e) {
    if (who() !== me) return
    if (e.status === 401) return expired()
    if (library.state !== 'ready') library.state = 'error'
  }
}
function expired() {
  setUser(null)
  show(readGuest())
  notify('登入已過期，請重新登入。', { bad: true, action: { label: '登入', to: loginRoute() } })
}
export const loginRoute = () => ({ path: '/login', query: { next: location.pathname + location.search } })

// 換使用者（登入、登出）時清掉上一份再載入，不同帳號的收藏不會混在一起
export async function switchUser(user) {
  setUser(user)
  Object.assign(library, { items: [], lists: [], state: 'loading' })
  await loadLibrary()
}
// 開啟頁面時後端可能還沒起來：先以訪客顯示，過幾秒再問一次；原本就登入的話，換成帳號的收藏
export async function startLibrary() {
  await loadMe()
  await loadLibrary()
  for (const s of [3, 5, 10, 20, 30, 60]) {
    if (account.known) return
    await new Promise((ok) => setTimeout(ok, s * 1000))
    if (!account.known && await loadMe(true) && account.user) await switchUser(account.user)
  }
}

watch(() => [library.items, library.lists], () => { if (!account.user && library.state === 'ready') writeGuest({ items: library.items, lists: library.lists }) }, { deep: true })
// 訪客：另一個分頁改了收藏就跟著更新。帳號：回到這個分頁時重新載入（可能在別的分頁或裝置登入、登出、改過收藏）
window.addEventListener('storage', (e) => {
  if (e.key !== KEY && e.key !== null) return
  const d = readGuest()
  guestCount.value = d.items.length
  if (!account.user && JSON.stringify(d) !== JSON.stringify({ items: library.items, lists: library.lists })) Object.assign(library, d)
})
document.addEventListener('visibilitychange', async () => {
  if (document.visibilityState !== 'visible' || Date.now() - loadedAt < 15000 || library.state === 'loading') return
  const me = who()
  if (!(await loadMe(true))) return
  if (who() !== me) {
    await switchUser(account.user)
    if (me && !account.user) notify('已登出：登入過期，或在別的分頁登出。', { action: { label: '登入', to: loginRoute() } })
  } else if (account.user) await loadLibrary()
})

// ---------------------------------------------------------------- 修改

// 清單名稱的檢查；登入後由後端檢查，這裡只給訪客用
const cleanName = (s) => String(s ?? '').replace(/\p{C}/gu, ' ').split(/\s+/).filter(Boolean).join(' ')
function guestListName(name, except = null) {
  const v = cleanName(name)
  if (!v || v.length > NAME_MAX) throw new UserError(`清單名稱要 1–${NAME_MAX} 個字。`)
  if (library.lists.some((l) => l.id !== except && l.name.toLowerCase() === v.toLowerCase())) throw new UserError(`已經有「${v}」這個清單。`)
  return v
}
const at = (r) => library.items.findIndex((x) => x.kind === r.kind && x.key === r.key)
function upsert(item) {
  const i = at(item)
  if (i >= 0) library.items[i] = item
  else { library.items.push(item); sortItems() }
}
// 後端查出的列號、名稱與時間補回剛收藏的那筆；筆記與清單不動，等回應時可能又改過了。已經取消收藏的不放回來
function settle(r) { const i = at(r); if (i >= 0) library.items[i] = { ...library.items[i], row: r.row, label: r.label, saved_at: r.saved_at } }
const drop = (refs) => { const s = new Set(refs.map((r) => idOf(r.kind, r.key))); library.items = library.items.filter((i) => !s.has(idOf(i.kind, i.key))) }

// 送出一個修改，排在前面的修改之後，連按「收藏、取消」時後端看到的順序才會一致。
// 等待期間登出或換了帳號就不送、也不採用回應，否則前一個人的內容會寫進訪客收藏；登入過期時換回訪客狀態
async function send(job) {
  const me = who()
  edits++
  const mine = (r) => { if (who() !== me) throw new UserError(SWITCHED); return r }
  const run = queue.then(mine).then(job)
  queue = run.catch(() => {})
  try { return mine(await run) } catch (e) {
    if (e.status === 401 && who() === me) expired()
    throw e
  }
}
// 先改畫面再送出；失敗時還原並說明。done：處理回應；action：依錯誤決定訊息旁的按鈕。回傳是否成功
async function change(apply, job, { done = () => {}, action = () => null } = {}) {
  const me = who()
  const before = { items: library.items.map((i) => ({ ...i })), lists: library.lists.map((l) => ({ ...l })) }
  apply()
  if (!me) return true
  try { done(await send(job)); return true } catch (e) {
    if (who() !== me) return false
    show(before)
    notify(errorText(e), { bad: true, action: action(e) })
    await loadLibrary() // 等待期間可能還有別的修改成功了，以後端為準
    return false
  }
}

let told = false
// 收藏一筆；item.lists 有值時一併加入那些清單
export async function save(item) {
  if (!account.user && library.items.length >= MAX_ITEMS && !savedItem(item.kind, item.key)) { notify(FULL, { bad: true }); return false }
  const full = { row: null, note: '', lists: [], saved_at: Date.now(), ...item }
  const ok = await change(() => upsert(full), () => api.putItem({ ...refOf(item), ...(full.lists.length ? { lists: full.lists } : {}) }), { done: settle })
  if (!ok) return false
  if (!account.user && !told && library.items.length === 1) { // 訪客的第一筆：說明存在哪裡，之後不重複
    told = true
    notify('已收藏在這個瀏覽器，登入後可存到帳號。', { action: { label: '登入', to: loginRoute() } })
  } else if (!notice.action?.to) { // 上面那則說明還在畫面上時不要蓋掉
    const into = full.lists.map(listName).filter(Boolean).join('、')
    notify(into ? `已收藏，並加入清單「${into}」。` : '已收藏。', { saved: [refOf(item)] })
  }
  return true
}
// 一次收藏多筆，已收藏的略過
export async function saveAll(items) {
  const now = Date.now()
  const fresh = items.filter((i) => !savedItem(i.kind, i.key)).map((i, n) => ({ row: null, note: '', lists: [], saved_at: now - n, ...i }))
  if (!fresh.length) { notify('選取的都已收藏。'); return }
  if (!account.user && library.items.length + fresh.length > MAX_ITEMS) { notify(FULL, { bad: true }); return }
  if (await change(() => fresh.forEach(upsert), () => sendImport({ items: fresh, lists: [] }))) notify(`已收藏 ${fresh.length} 筆。`, { saved: fresh.map(refOf) })
}
export async function remove(refs) {
  const gone = refs.map((r) => savedItem(r.kind, r.key)).filter(Boolean).map((i) => ({ ...i }))
  if (!gone.length) return
  if (await change(() => drop(gone), () => api.removeItems(gone.map(refOf)))) {
    notify(gone.length === 1 ? '已取消收藏。' : `已取消收藏 ${gone.length} 筆。`, { action: { label: '復原', run: () => restore(gone) } })
  }
}
function restore(items) {
  const alive = items.map((i) => ({ ...i, lists: i.lists.filter((x) => library.lists.some((l) => l.id === x)) })) // 清單可能已刪除
  const { items: sent } = portable({ items: alive, lists: library.lists })
  return change(() => alive.forEach(upsert), () => sendImport({ items: sent, lists: [] }))
}
export const toggle = (item) => (savedItem(item.kind, item.key) ? remove([item]) : save(item))

// 只更新：這筆已在別的裝置取消收藏時不會悄悄加回來，由使用者決定要不要連同筆記重新收藏
export const setNote = (item, note) => {
  const next = { ...item, note: note.trim() }
  return change(() => upsert(next), () => api.putItem({ ...refOf(item), note, create: false }),
    { action: (e) => (e.detail === 'item_removed' ? { label: '重新收藏', run: () => restore([next]) } : null) })
}

// 加入或移出清單；items 可以是一筆或多筆
export const assign = (listId, items, add) => change(() => {
  for (const it of items) {
    const cur = savedItem(it.kind, it.key)
    if (cur) upsert({ ...cur, lists: add ? [...new Set([...cur.lists, listId])] : cur.lists.filter((x) => x !== listId) })
  }
}, () => api.assignList(listId, items.map(refOf), add))

// 以下兩個由表單呼叫：名稱要等檢查過才改畫面，失敗時 throw（用 errorText 顯示在欄位旁）
const newList = (lists, name) => {
  if (lists.length >= MAX_LISTS) throw new UserError(`清單最多 ${MAX_LISTS} 個。`)
  return { id: Math.max(0, ...lists.map((x) => x.id)) + 1, name, created_at: Date.now() }
}
export async function createList(name) {
  const l = account.user ? await send(() => api.createList(name)) : newList(library.lists, guestListName(name))
  library.lists = [...library.lists.filter((x) => x.id !== l.id), l]; sortLists()
  return l
}
export async function renameList(id, name) {
  const l = account.user ? await send(() => api.renameList(id, name)) : { ...library.lists.find((x) => x.id === id), name: guestListName(name, id) }
  library.lists = library.lists.map((x) => (x.id === id ? l : x)); sortLists()
}
export const deleteList = (id) => change(() => {
  library.lists = library.lists.filter((l) => l.id !== id)
  library.items = library.items.map((i) => (i.lists.includes(id) ? { ...i, lists: i.lists.filter((x) => x !== id) } : i))
}, () => api.deleteList(id))

// items、lists 是 portable() 的格式；名稱（label）不送，由後端查
async function sendImport({ items, lists }) {
  const total = { added: 0, updated: 0, skipped: 0 }
  for (let i = 0; i === 0 || i < items.length; i += 1000) { // 後端一次最多收 2,000 筆
    const r = await api.importLibrary({ items: items.slice(i, i + 1000).map(({ label, ...x }) => x), lists: i ? [] : lists })
    for (const k in total) total[k] += r[k]
  }
  return total
}
// 併入另一份收藏（訪客收藏或匯出檔，格式同 portable()）→ { added, updated, skipped }；失敗時 throw
export async function importData({ items, lists }) {
  if (account.user) { // 結束後重新載入（中途失敗時，前面幾批已經存進去了）
    try { return await send(() => sendImport({ items, lists })) } finally { await loadLibrary() }
  }
  // 訪客：先向後端確認資料裡有這些項目，再依同樣規則合併（已有筆記的不覆蓋，清單取聯集）
  const known = []
  for (let i = 0; i < items.length; i += 200) known.push(...(await api.resolve(items.slice(i, i + 200).map(refOf))).items)
  if (account.user) return importData({ items, lists }) // 查詢期間登入了
  const next = { items: library.items.map((i) => ({ ...i, lists: [...i.lists] })), lists: library.lists.map((l) => ({ ...l })) }
  const listId = (name) => {
    const v = cleanName(name).slice(0, NAME_MAX)
    let l = next.lists.find((x) => x.name.toLowerCase() === v.toLowerCase())
    if (!l) next.lists.push(l = newList(next.lists, v))
    return l.id
  }
  lists.forEach(listId)
  const out = { added: 0, updated: 0, skipped: 0 }
  items.forEach((it, n) => {
    const d = known[n]
    if (!d) { out.skipped++; return }
    // 名稱與搜尋條件用後端回傳的，不採用檔案裡寫的
    const key = it.kind === 'search' ? searchKey(d) : it.key
    const label = it.kind === 'search' ? searchLabel(d) : d.title ?? d.name ?? d.label
    const ids = [...new Set((it.lists ?? []).map(listId))], note = String(it.note || '').slice(0, NOTE_MAX)
    const cur = next.items.find((x) => x.kind === it.kind && x.key === key)
    if (cur) {
      const merged = [...new Set([...cur.lists, ...ids])]
      if (merged.length > cur.lists.length || (note && !cur.note)) out.updated++
      cur.lists = merged; cur.note ||= note
    } else {
      next.items.push({ kind: it.kind, key, row: d.row ?? null, label, note, saved_at: Math.min(Number(it.saved_at) || Date.now(), Date.now()), lists: ids })
      out.added++
    }
  })
  if (next.items.length > MAX_ITEMS) throw new UserError(FULL)
  show(next)
  return out
}

export function mergeText({ added, updated, skipped }) {
  const out = [added && `加入 ${added} 筆`, updated && `更新 ${updated} 筆`].filter(Boolean).join('、')
  return (out ? `已${out}收藏` : '沒有新的收藏') + (skipped ? `；${skipped} 筆不在目前的資料裡，已略過。` : '。')
}
// 登入或註冊後把訪客收藏併進帳號，成功才清掉瀏覽器裡的那份
export async function mergeGuest() {
  const r = await importData(portable(readGuest()))
  clearGuest()
  return r
}

// ---------------------------------------------------------------- 顯示內容

const cache = reactive(new Map())
export const contentOf = (item) => cache.get(idOf(item.kind, item.key)) // undefined = 還沒載入；null = 資料裡沒有
// 補齊尚未載入的顯示內容；失敗時 throw，已載入的保留
export async function loadContent(items) {
  const need = items.filter((i) => !cache.has(idOf(i.kind, i.key)))
  for (let i = 0; i < need.length; i += 200) {
    const part = need.slice(i, i + 200)
    const r = await api.resolve(part.map(refOf))
    part.forEach((it, n) => cache.set(idOf(it.kind, it.key), r.items[n]))
  }
}
