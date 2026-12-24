// 帳號、收藏、推薦的 mock（記憶體內，重啟就清空）。格式與錯誤代碼依 docs/contracts/part-d.md
const users = new Map() // 小寫帳號 → { username, display_name, created_at, password, recovery, sessions, items, lists }
let nextId = 1

const ok = (json, status = 200) => ({ status, json })
const err = (status, code, message, field = null) => ({ status, json: { detail: { code, message, field } } })
const bad = {
  auth: () => err(401, 'auth_required', '請先登入。'),
  password: (field = 'password') => err(403, 'wrong_password', '密碼不正確。', field),
  item: () => err(404, 'unknown_item', '資料裡沒有這一筆，無法收藏。'),
  list: () => err(404, 'unknown_list', '找不到這個清單，可能已在別的裝置刪除。'),
}
const token = () => Math.random().toString(36).slice(2) + Math.random().toString(36).slice(2)
const recovery = () => Array.from({ length: 4 }, () => token().slice(0, 4).toUpperCase()).join('-')
const cookieOf = (t, remember) => `session=${t}; Path=/api; HttpOnly; SameSite=Strict${t ? (remember ? '; Max-Age=2592000' : '') : '; Max-Age=0'}`
const pub = ({ username, display_name, created_at }) => ({ username, display_name, created_at })
const clean = (s) => String(s ?? '').split(/\s+/).filter(Boolean).join(' ')

function open(u, remember, extra = {}, status = 200) {
  const t = token(), now = Date.now()
  u.sessions.push({ id: nextId++, token: t, device: 'Chrome・Windows', remember: !!remember, created_at: now, last_seen_at: now })
  return { ...ok({ user: pub(u), ...extra }, status), cookie: cookieOf(t, remember) }
}
function checkNew(pw, username, field) {
  if (String(pw).length < 8) return err(422, 'weak_password', '密碼至少要 8 個字元。', field)
  if (String(pw).toLowerCase() === username.toLowerCase()) return err(422, 'weak_password', '密碼不可與帳號相同。', field)
}

// 回傳 { status, json, cookie? }；不是這裡管的路徑回 null。data：{ papers: { row: Paper }, authors, categories }
export function accounts(method, p, body, cookies, data) {
  const papers = Object.values(data.papers)
  const lookup = {
    paper: (k) => { const x = papers.find((v) => v.arxiv_id === k); return x && { ...x, abstract: undefined } },
    author: (k) => data.authors.find((a) => a.id === k),
    category: (k) => data.categories.find((c) => c.label === k),
    search: (k) => { try { const [q, cat, from, to] = JSON.parse(k); return q ? { q, cat, from, to } : null } catch (e) { return null } },
  }
  const find = (it) => lookup[it.kind]?.(it.key) ?? null
  const labelOf = (kind, d) => (kind === 'search' ? [d.q, d.cat, d.from || d.to ? `${d.from ?? ''}–${d.to ?? ''}` : ''].filter(Boolean).join('・') : d.title ?? d.name ?? d.label)

  if (p === '/saved/resolve') return ok({ items: body.items.map(find) })
  if (p === '/saved/recommend') {
    const skip = new Set([...body.seeds, ...body.exclude])
    const y = (x) => Number(x.v1.slice(0, 4))
    const pool = papers.filter((x) => !skip.has(x.row) && (!body.category || x.labels.includes(body.category)) && (!body.year_from || y(x) >= body.year_from) && (!body.year_to || y(x) <= body.year_to))
    const conds = [...(body.category ? [{ labels: { match: { value: body.category } } }] : []),
      ...(body.year_from || body.year_to ? [{ v1_ts: { range: { ...(body.year_from ? { gte: Date.UTC(body.year_from, 0, 1) / 1000 } : {}), ...(body.year_to ? { lt: Date.UTC(body.year_to + 1, 0, 1) / 1000 } : {}) } } }] : [])]
    return ok({
      query: { purpose: 'recommend', vector: `${body.seeds.length} saved papers, one search each (rows ${body.seeds.join(', ')})`, seeds: body.seeds, excluded: skip.size,
        filter: { and: [...conds, { not: { rows: { match: { any: [...skip].sort((a, b) => a - b) } } } }] }, eligible: pool.length, k: body.k + 10, requested_k: body.k, engine: 'router/exact', ann_latency_ms: 21, latency_ms: 24.5, source: 'live' },
      seeds: body.seeds.map((r) => ({ row: r, title: data.papers[r]?.title })),
      results: pool.map((x, i) => ({ ...x, abstract: undefined, best_rank: i + 1, similarity: 0.8 - i * 0.04, near: body.seeds.slice(0, 3).map((r, j) => ({ row: r, similarity: 0.8 - i * 0.04 - j * 0.02 })), near_count: body.seeds.length })),
    })
  }
  if (!p.startsWith('/auth/') && !p.startsWith('/library')) return null

  const t = /(?:^|;\s*)session=([^;]*)/.exec(cookies || '')?.[1]
  const me = t ? [...users.values()].find((u) => u.sessions.some((s) => s.token === t)) : null
  const at = `${method} ${p}`
  if (at === 'GET /auth/me') return ok({ user: me ? pub(me) : null })
  if (at === 'POST /auth/register') {
    const name = clean(body.username), taken = users.has(name.toLowerCase())
    if (!/^[A-Za-z0-9][A-Za-z0-9_.-]{2,29}$/.test(name)) return err(422, 'bad_username', '帳號要 3–30 個字元，只能用英文字母、數字、底線、連字號與句點，且以字母或數字開頭。', 'username')
    const weak = checkNew(body.password, name, 'password')
    if (weak) return weak
    if (taken) return err(409, 'username_taken', '這個帳號已經有人使用。', 'username')
    const u = { username: name, display_name: clean(body.display_name) || name, created_at: Date.now(), password: body.password, recovery: recovery(), sessions: [], items: [], lists: [] }
    users.set(name.toLowerCase(), u)
    return open(u, body.remember, { recovery_code: u.recovery }, 201)
  }
  if (at === 'POST /auth/login') {
    const u = users.get(clean(body.username).toLowerCase())
    return u?.password === body.password ? open(u, body.remember) : err(401, 'bad_credentials', '帳號或密碼不正確。')
  }
  if (at === 'POST /auth/recover') {
    const u = users.get(clean(body.username).toLowerCase())
    if (!u || u.recovery !== clean(body.recovery_code).toUpperCase()) return err(401, 'bad_recovery', '帳號或救援碼不正確。')
    const weak = checkNew(body.new_password, u.username, 'new_password')
    if (weak) return weak
    Object.assign(u, { password: body.new_password, recovery: recovery(), sessions: [] })
    return open(u, false, { recovery_code: u.recovery })
  }
  if (at === 'POST /auth/logout') {
    if (me) me.sessions = me.sessions.filter((s) => s.token !== t)
    return { ...ok({ ok: true }), cookie: cookieOf('') }
  }
  if (!me) return bad.auth()

  if (at === 'PATCH /auth/me') { me.display_name = clean(body.display_name) || me.username; return ok({ user: pub(me) }) }
  if (at === 'POST /auth/password') {
    if (body.current_password !== me.password) return bad.password('current_password')
    const weak = checkNew(body.new_password, me.username, 'new_password')
    if (weak) return weak
    if (body.new_password === me.password) return err(422, 'same_password', '新密碼與目前的密碼相同。', 'new_password')
    const n = me.sessions.length
    me.password = body.new_password
    me.sessions = me.sessions.filter((s) => s.token === t)
    return ok({ signed_out: n - 1 })
  }
  if (at === 'POST /auth/recovery-code') return body.password === me.password ? ok({ recovery_code: (me.recovery = recovery()) }) : bad.password()
  if (at === 'GET /auth/sessions') return ok(me.sessions.map(({ token: x, ...s }) => ({ ...s, current: x === t })).sort((a, b) => b.current - a.current))
  if (method === 'DELETE' && p.startsWith('/auth/sessions')) {
    const id = Number(p.split('/')[3]), n = me.sessions.length
    me.sessions = me.sessions.filter((s) => (id ? s.id !== id : s.token === t))
    return ok({ signed_out: n - me.sessions.length })
  }
  if (at === 'POST /auth/delete') {
    if (body.password !== me.password) return bad.password()
    users.delete(me.username.toLowerCase())
    return { ...ok({ ok: true }), cookie: cookieOf('') }
  }

  // ---------------------------------------------------------------- 收藏
  const saved = (it) => me.items.find((x) => x.kind === it.kind && x.key === it.key)
  const all = () => ({ items: [...me.items].sort((a, b) => b.saved_at - a.saved_at), lists: [...me.lists].sort((a, b) => (a.name < b.name ? -1 : 1)) })
  const addList = (name) => { const l = { id: nextId++, name, created_at: Date.now() }; me.lists.push(l); return l }
  const byName = (name, except) => me.lists.find((l) => l.id !== except && l.name.toLowerCase() === clean(name).toLowerCase())
  const create = (it, d) => {
    const x = { kind: it.kind, key: it.key, row: d.row ?? null, label: labelOf(it.kind, d), note: clean(it.note), saved_at: Math.min(it.saved_at ?? Date.now(), Date.now()), lists: [] }
    me.items.push(x)
    return x
  }
  const nameProblem = (except) => {
    const v = clean(body.name)
    if (!v || v.length > 40) return err(422, 'bad_list_name', '清單名稱要 1–40 個字。', 'name')
    if (byName(v, except)) return err(409, 'list_exists', `已經有「${v}」這個清單。`, 'name')
  }
  if (at === 'GET /library') return ok(all())
  if (at === 'PUT /library/items') {
    if (body.create === false && !saved(body)) return err(409, 'item_removed', '這筆收藏已在別的分頁或裝置取消，剛才的修改沒有存入。')
    const d = find(body), x = saved(body) ?? (d && create(body, d))
    if (!x) return bad.item()
    if (body.note != null) x.note = body.note.trim()
    if (body.lists != null) { if (body.lists.some((id) => !me.lists.some((l) => l.id === id))) return bad.list(); x.lists = [...body.lists] }
    return ok(x)
  }
  if (at === 'POST /library/items/remove') {
    const n = me.items.length
    me.items = me.items.filter((x) => !body.items.some((i) => i.kind === x.kind && i.key === x.key))
    return ok({ removed: n - me.items.length })
  }
  if (at === 'POST /library/lists') return nameProblem() ?? ok(addList(clean(body.name)), 201)
  if (at === 'POST /library/import') {
    const out = { added: 0, updated: 0, skipped: 0 }
    const listId = (n) => (byName(n) ?? addList(clean(n))).id
    body.lists.forEach(listId)
    for (const it of body.items) {
      const d = find(it)
      if (!d) { out.skipped++; continue }
      const ids = (it.lists ?? []).map(listId), old = saved(it), x = old ?? create(it, d)
      const lists = [...new Set([...x.lists, ...ids])]
      if (!old) out.added++
      else if (lists.length > x.lists.length || (it.note && !x.note)) out.updated++
      Object.assign(x, { lists, note: x.note || clean(it.note) })
    }
    return ok(out)
  }
  const m = /^\/library\/lists\/(\d+)(\/items)?$/.exec(p)
  const list = m && me.lists.find((l) => l.id === Number(m[1]))
  if (m && !list) return bad.list()
  if (m?.[2]) {
    for (const it of body.items) { const x = saved(it); if (x) x.lists = body.add ? [...new Set([...x.lists, list.id])] : x.lists.filter((id) => id !== list.id) }
    return ok({ changed: body.items.length })
  }
  if (m && method === 'PATCH') return nameProblem(list.id) ?? ok(Object.assign(list, { name: clean(body.name) }))
  if (m && method === 'DELETE') {
    me.lists = me.lists.filter((l) => l !== list)
    me.items.forEach((x) => { x.lists = x.lists.filter((id) => id !== list.id) })
    return ok({ ok: true })
  }
  return null
}
