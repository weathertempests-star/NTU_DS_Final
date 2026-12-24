<script setup>
// 搜尋條件：放在結果清單上方，用一句白話說明「這份清單怎麼來的」，條件畫成標籤；
// 查詢向量、filter JSON、k、引擎等原始資料收在「技術細節」（作業要求的 query／filter／ranked results，F8）。
// purpose、context 都可省略（舊用法只傳 query），省略時由 query 推斷。
import { computed } from 'vue'
import { num } from '../lib/format.js'
import { describeQuery, fmtMs } from '../lib/query.js'
const props = defineProps({
  query: Object,
  purpose: { type: String, default: null }, // reps | before | after | search | recommend
  context: { type: Object, default: null }, // { shown, rankBy, importanceCoverage }（見 lib/query.js）
})
const d = computed(() => (props.query ? describeQuery(props.query, props.purpose, props.context || {}) : null))
// 數字陣列（例如排除的列號）寫成一行，不要一個數字佔一行
const filterJson = computed(() => JSON.stringify(props.query?.filter ?? null, null, 2).replace(/\[[\d,\s]+\]/g, (m) => m.replace(/\s+/g, ' ')))
</script>
<template>
  <div v-if="query" class="qi" data-testid="query-inspector" :data-purpose="d.purpose || undefined">
    <p class="qi-line" data-testid="query-line">
      <svg class="qi-ico" width="14" height="14" viewBox="0 0 18 18" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><circle cx="8" cy="8" r="5.5"/><path d="M12.5 12.5L16 16"/></svg>
      <span class="qi-text"><template v-for="(s, i) in d.parts" :key="i"><span v-if="s.tags" class="qi-tags"><span v-for="(t, j) in s.tags" :key="j" class="qi-tag" :class="[t.kind, { neg: t.neg }]" :title="t.title">{{ t.text }}</span></span><b v-else-if="'n' in s" class="num">{{ num(s.n) }}</b><template v-else>{{ s.t }}</template></template><span class="qi-ms num">・{{ fmtMs(query.latency_ms) }}</span></span>
    </p>
    <details class="qi-tech" data-testid="query-tech">
      <summary>技術細節<span class="mute">（查詢向量、篩選條件、k、引擎）</span></summary>
      <dl>
        <dt>查詢向量</dt><dd><code>{{ query.vector }}</code></dd>
        <dt>篩選條件</dt><dd><pre class="qi-json" data-testid="query-filter">{{ filterJson }}</pre></dd>
        <dt>符合條件</dt><dd class="num">{{ num(query.eligible) }} 篇</dd>
        <dt>k</dt><dd class="num">{{ query.k }}<span v-if="query.requested_k">（顯示 {{ query.requested_k }}，多取的用於去重）</span></dd>
        <template v-if="query.rounds > 1"><dt>查詢回合</dt><dd class="num">{{ query.rounds }} 次（去重後不足 {{ query.requested_k ?? query.k }} 篇時加大 k 重查）</dd></template>
        <dt>引擎</dt><dd>{{ query.engine === 'exact' ? 'exact（精確搜尋）' : query.engine }}</dd>
        <dt>耗時</dt><dd class="num">{{ query.latency_ms }} ms・{{ query.source === 'cache' ? '快取' : '即時計算' }}</dd>
      </dl>
    </details>
  </div>
</template>
<style scoped>
.qi { font-size:13.5px; color:var(--ink-2) }
.qi-line { margin:0; display:flex; gap:8px; align-items:flex-start; line-height:1.85 }
.qi-ico { flex:none; margin-top:6px; color:var(--mute) }
.qi-text { min-width:0 }
.qi-text b { color:var(--ink) }
.qi-tags { display:inline-flex; flex-wrap:wrap; gap:4px; vertical-align:1px; margin:0 2px }
.qi-tag { display:inline-flex; align-items:center; padding:0 8px; border-radius:6px; font-size:12.5px; font-weight:600; line-height:20px; white-space:nowrap;
  background:var(--accent-soft); color:var(--accent); border:1px solid var(--accent-line) }
.qi-tag.time, .qi-tag.other { background:var(--surface-2); color:var(--ink); border-color:var(--line-strong) }
.qi-tag.neg { text-decoration:line-through; text-decoration-thickness:1px }
.qi-ms { color:var(--mute); font-size:12.5px; white-space:nowrap }
.qi-tech { margin:2px 0 0 22px; font-size:12.5px }
.qi-tech summary { cursor:pointer; color:var(--mute); font-weight:600; width:max-content; max-width:100% }
.qi-tech summary:hover { color:var(--accent) }
.qi-tech summary .mute { font-weight:400; font-size:12px }
.qi-tech dl { display:grid; grid-template-columns:max-content minmax(0,1fr); gap:4px 14px; margin:8px 0 2px; padding:10px 12px; border:1px dashed var(--line-strong); border-radius:var(--radius); background:var(--surface-2) }
.qi-tech dt { color:var(--mute) }
.qi-tech dd { margin:0; min-width:0; overflow-wrap:anywhere }
.qi-json { margin:0; max-height:220px; overflow:auto; font-family:var(--mono); font-size:12px; line-height:1.45; white-space:pre-wrap; overflow-wrap:anywhere; color:var(--ink) }
</style>
