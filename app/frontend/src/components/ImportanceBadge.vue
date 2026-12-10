<script setup>
// 重要程度：同年同類別內的被引百分位。沒有資料時明講，不留空白。
import { computed } from 'vue'
import { num, topPct } from '../lib/format.js'
const props = defineProps({ importance: Object })
const has = computed(() => props.importance && props.importance.percentile != null)
const top = computed(() => (has.value ? topPct(props.importance.percentile) : null))
</script>
<template>
  <span v-if="has" class="chip" :class="{ good: top <= 5 }" title="在同年、同類別論文中的被引用排名（資料來源：OpenAlex）">
    <svg v-if="top <= 5" width="11" height="11" viewBox="0 0 12 12" fill="currentColor" aria-hidden="true"><path d="M6 .8l1.6 3.3 3.6.5-2.6 2.5.6 3.6L6 9l-3.2 1.7.6-3.6L.8 4.6l3.6-.5z"/></svg>
    被引前 {{ top }}%<span class="num" style="opacity:.75">・{{ num(importance.cited_by_count) }} 次</span>
  </span>
  <span v-else-if="importance && importance.cited_by_count != null" class="chip">被引 {{ num(importance.cited_by_count) }} 次</span>
  <span v-else class="chip plain" title="OpenAlex 尚未收錄或尚未抓取，不代表不重要">尚無引用資料</span>
</template>
