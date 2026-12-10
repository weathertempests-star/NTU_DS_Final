<script setup>
// 查詢檢視器：讓使用者看到這次搜尋實際用了什麼向量、什麼篩選條件、花了多久
import { num } from '../lib/format.js'
defineProps({ query: Object })
</script>
<template>
  <details v-if="query" class="inspector" data-testid="query-inspector">
    <summary>這次搜尋怎麼做的　<span class="num" style="font-weight:400">從 {{ num(query.eligible) }} 篇中搜尋・{{ query.latency_ms }} ms</span></summary>
    <dl>
      <dt>查詢向量</dt><dd>{{ query.vector }}</dd>
      <dt>篩選條件</dt><dd><code>{{ JSON.stringify(query.filter) }}</code></dd>
      <dt>符合篩選的論文</dt><dd class="num">{{ num(query.eligible) }} 篇</dd>
      <dt>取回筆數 k</dt><dd class="num">{{ query.k }}<span v-if="query.requested_k">（顯示 {{ query.requested_k }}，多取的用來去除重複）</span></dd>
      <dt>搜尋引擎</dt><dd>{{ query.engine === 'exact' ? '精確搜尋（exact）' : query.engine }}</dd>
      <dt>耗時</dt><dd class="num">{{ query.latency_ms }} ms・{{ query.source === 'cache' ? '來自快取' : '即時計算' }}</dd>
    </dl>
  </details>
</template>
