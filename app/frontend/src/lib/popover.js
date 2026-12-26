// 小選單的開關：點外面或按 Esc 關閉；按 Esc 時焦點回到開啟它的按鈕（帶 aria-expanded 的那個）
import { ref, onMounted, onUnmounted, nextTick } from 'vue'
export function usePopover() {
  const open = ref(false)
  const root = ref(null) // 模板裡包住按鈕與選單的元素
  const outside = (e) => { if (open.value && !root.value?.contains(e.target)) open.value = false }
  onMounted(() => document.addEventListener('pointerdown', outside))
  onUnmounted(() => document.removeEventListener('pointerdown', outside))
  function close() {
    if (!open.value) return
    open.value = false
    nextTick(() => root.value?.querySelector('[aria-expanded]')?.focus())
  }
  return { open, root, close }
}
