<script setup>
// 複製單篇論文的 BibTeX；多篇的匯出在收藏頁
import { ref } from 'vue'
import { bibtex, copyText } from '../lib/exporting.js'
import { notify } from '../lib/notice.js'
const props = defineProps({ paper: { type: Object, required: true }, plain: Boolean }) // plain：文字按鈕
const done = ref(false)
async function copy() {
  if (!(await copyText(bibtex([props.paper])))) { notify('瀏覽器不允許複製到剪貼簿。', { bad: true }); return }
  done.value = true
  setTimeout(() => { done.value = false }, 1800)
}
</script>
<template>
  <button type="button" :class="plain ? 'link-btn' : 'btn quiet sm'" data-testid="copy-bib" @click="copy">{{ done ? '已複製' : '複製 BibTeX' }}</button>
</template>
