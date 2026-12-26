<script setup>
// 短訊息：已收藏（可直接加入清單）、已取消收藏＋復原、儲存失敗。
// role="status" 的那行一直在畫面上，內容改變時螢幕報讀器才會唸；只唸訊息本身，不唸按鈕與清單選單
import { ref, computed } from 'vue'
import { useRouter } from 'vue-router'
import { notice, dismiss, hold, resume } from '../lib/notice.js'
import { savedItem } from '../lib/library.js'
import ListPicker from './ListPicker.vue'
const router = useRouter()
const box = ref(null)
const saved = computed(() => notice.saved.map((r) => savedItem(r.kind, r.key)).filter(Boolean))
// 滑鼠移開、但還在裡面輸入（或相反）時先不計時
function leave(e) { if (!(e.type === 'mouseleave' ? box.value?.contains(document.activeElement) : box.value?.contains(e.relatedTarget) || box.value?.matches(':hover'))) resume() }
function act() {
  const a = notice.action
  dismiss()
  if (a.to) router.push(a.to); else a.run()
}
</script>
<template>
  <div class="notice-area">
    <span class="sr-only" role="status" aria-live="polite">{{ notice.text }}</span>
    <transition name="fade">
      <div v-if="notice.text" ref="box" class="notice" :class="{ bad: notice.bad }" data-testid="notice" @mouseenter="hold" @mouseleave="leave" @focusin="hold" @focusout="leave">
        <span aria-hidden="true">{{ notice.text }}</span>
        <ListPicker v-if="saved.length" :items="saved" plain up class="pick" />
        <button v-if="notice.action" type="button" class="act" data-testid="notice-action" @click="act">{{ notice.action.label }}</button>
        <button type="button" class="x" aria-label="關閉訊息" @click="dismiss">✕</button>
      </div>
    </transition>
  </div>
</template>
<style scoped>
.notice-area { position:fixed; left:24px; bottom:18px; z-index:60; max-width:min(440px,calc(100vw - 32px)) }
.notice { display:flex; align-items:center; gap:14px; padding:9px 8px 9px 16px; border-radius:var(--radius); background:var(--ink); color:var(--surface); box-shadow:var(--shadow-lg); font-size:14px }
.notice button { border:0; background:none; color:inherit; border-radius:var(--radius-sm); white-space:nowrap }
.notice .act, .pick :deep(> .link-btn) { font-weight:700; margin:0; padding:4px 8px; color:inherit; text-decoration:underline; text-underline-offset:3px; white-space:nowrap }
/* 清單選單對齊訊息的左緣，窄螢幕也不會超出畫面 */
.notice { position:relative } .notice .pick { position:static } .pick :deep(.menu.up) { right:auto; left:0; bottom:calc(100% + 8px) }
.notice .x { padding:4px 8px; opacity:.75 }
.notice button:hover { background:color-mix(in srgb,var(--surface) 18%,transparent); opacity:1 }
.notice.bad { background:var(--bad); color:var(--surface) }
/* 畫面底部有「已選 N 篇」時往上讓開；窄螢幕的那一列會折成兩三行 */
body:has(.tray) .notice-area { bottom:84px }
@media (max-width:700px) { .notice-area { left:16px } body:has(.tray) .notice-area { bottom:156px } }
</style>
