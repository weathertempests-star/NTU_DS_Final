<script setup>
// 用詞變化：「↓ recurrent → ↑ transformer · bert」；abs 裡的詞（加入摘要後才出現）加虛線底線
import { computed } from 'vue'
const props = defineProps({
  terms: Object, // {down, up}
  abs: { type: Array, default: () => [] },
  n: { type: Number, default: 3 },
})
const groups = computed(() => {
  const t = props.terms
  if (!t) return []
  return [['↓', (t.down ?? []).slice(0, props.n)], ['↑', (t.up ?? []).slice(0, props.n)]].filter(([, ws]) => ws.length)
})
const isAbs = (w) => props.abs.includes(w)
</script>
<template>
  <template v-for="([arrow, ws], gi) in groups" :key="arrow"><template v-if="gi"> → </template>{{ arrow }} <template v-for="(w, wi) in ws" :key="w"><template v-if="wi"> · </template><span :class="{ 'from-abs': isAbs(w) }" :title="isAbs(w) ? '加入摘要後才出現' : undefined">{{ w }}</span></template></template>
</template>
