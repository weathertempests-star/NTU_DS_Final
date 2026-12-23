// 記住使用者走過的路（類別、年份、看過的種子），讓麵包屑能顯示標題而不是編號
import { reactive, watch } from 'vue'
const KEY = 'journey.v1'
const saved = (() => { try { return JSON.parse(sessionStorage.getItem(KEY)) || {} } catch (e) { return {} } })()
// entity：最近看的時間軸，格式為 { type, id, label }（type 為 category 或 author）
const asEntity = (v) => (typeof v === 'string' ? { type: 'category', id: v, label: v } : v || null)
export const journey = reactive({ entity: asEntity(saved.entity ?? saved.category), year: saved.year || null, titles: saved.titles || {} })
watch(journey, (j) => { try { sessionStorage.setItem(KEY, JSON.stringify(j)) } catch (e) {} }, { deep: true })
export function remember(row, title) { if (row != null && title) journey.titles[row] = title }
export const titleOf = (row) => journey.titles[row] || `論文 #${row}`
