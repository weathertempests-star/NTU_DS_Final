<script setup>
// 收藏切換鈕。清單列用只有圖示的版本（名稱帶標題，螢幕報讀器才分得出是哪一篇）；頁首用帶文字的版本（what：類別、作者…）。
import { computed } from 'vue'
import { savedItem, toggle } from '../lib/library.js'
const props = defineProps({
  item: { type: Object, required: true }, // { kind, key, row?, label }
  what: String, // 有給就顯示文字「收藏類別」
})
const on = computed(() => !!savedItem(props.item.kind, props.item.key))
</script>
<template>
  <button type="button" :class="what ? 'btn quiet sm save-text' : 'save-ico'" :aria-pressed="on" data-testid="save"
          :aria-label="what ? undefined : `收藏「${item.label}」`" :title="on ? '取消收藏' : '收藏'" @click="toggle(item)">
    <svg width="16" height="16" viewBox="0 0 16 16" :fill="on ? 'currentColor' : 'none'" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round" aria-hidden="true"><path d="M4 2.2h8v11.6l-4-3-4 3z"/></svg>
    <template v-if="what">{{ on ? '已收藏' : `收藏${what}` }}</template>
  </button>
</template>
<style scoped>
.save-ico { display:grid; place-items:center; width:32px; height:32px; margin:-5px -8px 0 0; padding:0; border:0; border-radius:var(--radius-sm); background:none; color:var(--mute) }
.save-ico:hover { background:var(--surface-2); color:var(--ink) }
.save-ico[aria-pressed="true"] { color:var(--ink) }
.save-text[aria-pressed="true"] { background:var(--surface-2); color:var(--ink); border-color:var(--ink-2) }
.save-text svg { width:14px; height:14px; margin-left:-2px }
</style>
