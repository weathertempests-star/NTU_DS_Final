// 記住使用者走過的路（類別、年份、看過的種子），讓麵包屑能顯示標題而不是編號
import { reactive, watch } from 'vue'
const KEY = 'journey.v1'
const saved = (() => { try { return JSON.parse(sessionStorage.getItem(KEY)) || {} } catch (e) { return {} } })()
// entity：最近看的時間軸，格式為 { type, id, label }（type 為 category 或 author）
const asEntity = (v) => (typeof v === 'string' ? { type: 'category', id: v, label: v } : v || null)
export const journey = reactive({ entity: asEntity(saved.entity ?? saved.category), year: saved.year || null, titles: saved.titles || {} })
watch(journey, (j) => { try { sessionStorage.setItem(KEY, JSON.stringify(j)) } catch (e) {} }, { deep: true })
export function remember(row, title) { if (row != null && title) journey.titles[row] = title }
// 種子論文在麵包屑上的位置：剛看的時間軸包含這篇就沿用，否則改成它的第一個類別；年份不同就不寫年份
export function placeSeed(seed, authors = []) {
  const e = journey.entity
  if (!e || !(e.type === 'author' ? authors.some((a) => a.id === e.id) : seed.labels.includes(e.id))) {
    const id = seed.labels[0]
    journey.entity = id ? { type: 'category', id, label: id } : null
    journey.year = null
  } else if (journey.year !== Number(String(seed.v1).slice(0, 4))) journey.year = null
}
export function leaveJourney() { journey.entity = null; journey.year = null }
export const titleOf = (row) => journey.titles[row] || `論文 #${row}`
