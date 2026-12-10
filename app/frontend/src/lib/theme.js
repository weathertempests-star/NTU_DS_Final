// 主題：auto（跟系統）／light／dark；圖表顏色從 CSS 變數讀
import { ref, watchEffect } from 'vue'
const mq = window.matchMedia('(prefers-color-scheme: dark)')
export const theme = ref(localStorage.getItem('theme') || 'auto')
export const isDark = ref(false)
function apply() {
  if (theme.value === 'auto') { delete document.documentElement.dataset.theme; localStorage.removeItem('theme') }
  else { document.documentElement.dataset.theme = theme.value; localStorage.setItem('theme', theme.value) }
  isDark.value = theme.value === 'dark' || (theme.value === 'auto' && mq.matches)
}
watchEffect(apply)
mq.addEventListener('change', apply)
export function toggleTheme() { theme.value = isDark.value ? 'light' : 'dark' }
export function cssVar(name) { return getComputedStyle(document.documentElement).getPropertyValue(name).trim() }
