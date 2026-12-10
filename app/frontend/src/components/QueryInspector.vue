<script setup>
// 查詢檢視器：顯示向量來源、filter、eligible、引擎、延遲、live/cache
defineProps({ query: Object })
</script>
<template>
  <details v-if="query" class="inspector mute" data-testid="query-inspector">
    <summary>查詢檢視器</summary>
    <div>向量來源：{{ query.vector }}</div>
    <div>filter：<code>{{ JSON.stringify(query.filter) }}</code></div>
    <div>符合筆數 eligible：{{ query.eligible }}　k：{{ query.k }}</div>
    <div>引擎：{{ query.engine }}　延遲：{{ query.latency_ms }} ms　來源：{{ query.source === 'cache' ? '快取 cache' : '即時 live' }}</div>
  </details>
</template>
