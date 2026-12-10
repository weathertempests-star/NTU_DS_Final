// 記住使用者走過的路（領域、年份、看過的種子），讓麵包屑能顯示標題而不是編號
import { reactive, watch } from 'vue'
const KEY = 'journey.v1'
const saved = (() => { try { return JSON.parse(sessionStorage.getItem(KEY)) || {} } catch (e) { return {} } })()
export const journey = reactive({ category: saved.category || null, year: saved.year || null, titles: saved.titles || {} })
watch(journey, (j) => { try { sessionStorage.setItem(KEY, JSON.stringify(j)) } catch (e) {} }, { deep: true })
export function remember(row, title) { if (row != null && title) journey.titles[row] = title }
export const titleOf = (row) => journey.titles[row] || `論文 #${row}`
