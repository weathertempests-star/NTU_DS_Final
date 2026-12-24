// 登入狀態。user 為 null 就是訪客：所有功能照常使用，差別只在收藏存在瀏覽器還是帳號（見 library.js）。
import { reactive } from 'vue'
import { api } from '../api.js'

// user：{ username, display_name, created_at }；ready：問過一次了；known：後端回答過（後端還沒起來時是 false）
export const account = reactive({ user: null, ready: false, known: false })

let pending = null
let turn = 0 // 登入、登出時加一；在那之前送出的查詢已過時，回來後不採用
export function setUser(user) { turn++; account.user = user; account.known = true }
// 啟動時查一次登入狀態；路由守衛與收藏都等同一個請求。回傳是否更新了狀態。連不上後端時先當成訪客，下次呼叫再查
export function loadMe(force = false) {
  if (force) pending = null
  const n = turn
  return (pending ??= api.me()
    .then((r) => { if (n !== turn) return false; account.user = r.user; account.known = true; return true })
    .catch((e) => { pending = null; account.known ||= e.status === 404; return false }) // 404：沒有帳號功能的舊後端
    .finally(() => { account.ready = true }))
}

// 登入後要回到的頁面：只接受站內路徑，避免 ?next= 被拿來導到別的網站
export function safeNext(v) {
  const s = Array.isArray(v) ? v[0] : v
  return typeof s === 'string' && /^\/(?![/\\])/.test(s) && !/^\/(login|register|recover)\b/.test(s) ? s : '/'
}
