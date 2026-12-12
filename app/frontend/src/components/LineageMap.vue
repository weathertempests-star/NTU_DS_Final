<script setup>
// 脈絡圖：用已完成的 AI 關係判讀（/llm/relations）排出「方法前身 → 種子 → 延伸／應用」，
// 「同問題・不同方法」放在下方；「只是字面相似」不列入。不另外呼叫 LLM。
// 點一篇送出 pick（由頁面捲到清單中的那篇），滑過送出 hover（與時間軸縮圖、清單連動）。
import { computed } from 'vue'
import { gap } from '../lib/format.js'
const props = defineProps({
  seed: Object,
  papers: { type: Array, default: () => [] }, // 縱向結果（前後兩欄合併）
  rel: { type: Object, default: () => ({}) }, // row -> { relation, reason }
  hot: [Number, String],
})
const emit = defineEmits(['hover', 'pick'])

const by = computed(() => {
  const g = { method_precursor: [], extension: [], same_problem: [], lexical_only: [] }
  for (const p of props.papers) {
    const k = props.rel[p.row]?.relation
    if (g[k]) g[k].push(p)
  }
  for (const k in g) g[k].sort((a, b) => a.v1_ts - b.v1_ts) // 依時間先後
  return g
})
const SIDES = [
  { key: 'method_precursor', label: '方法前身', color: 'var(--rel-precursor)', empty: 'AI 沒有判定出方法前身' },
  { key: 'extension', label: '延伸／應用', color: 'var(--rel-ext)', empty: 'AI 沒有判定出延伸或應用' },
]
const hasEv = (p) => !!(p.evidence && (p.evidence.cites_seed || p.evidence.cited_by_seed))
const yearOf = (p) => String(p.v1 || '').slice(0, 4)
const reason = (p) => props.rel[p.row]?.reason || ''
</script>
<template>
  <section class="card lm" data-testid="lineage" aria-label="脈絡圖">
    <div class="spread lm-top">
      <div>
        <h3>脈絡圖</h3>
        <div class="mute small">依 AI 解讀的關係排列，箭頭是方法傳承的方向。點一篇可跳到清單中的位置。</div>
      </div>
      <span v-if="by.lexical_only.length" class="mute small num">另有 {{ by.lexical_only.length }} 篇只是字面相似，未列入</span>
    </div>

    <div class="lm-flow">
      <template v-for="(s, i) in SIDES" :key="s.key">
        <div v-if="i === 1" class="lm-arrow" aria-hidden="true"><svg viewBox="0 0 36 14" width="36" height="14"><path d="M1 7h31M26 2l6 5-6 5" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg></div>
        <div v-if="i === 1" class="lm-seed">
          <div class="eyebrow">種子</div>
          <div class="lm-t">{{ seed.title }}</div>
          <div class="lm-m num">{{ seed.v1 }}</div>
        </div>
        <div v-if="i === 1" class="lm-arrow" aria-hidden="true"><svg viewBox="0 0 36 14" width="36" height="14"><path d="M1 7h31M26 2l6 5-6 5" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg></div>
        <div class="lm-col" :style="{ '--c': s.color }" :data-testid="`lineage-${s.key}`">
          <div class="lm-h"><i></i>{{ s.label }}<span class="num">{{ by[s.key].length }}</span></div>
          <button v-for="p in by[s.key]" :key="p.row" type="button" class="lm-node" :class="{ hot: hot === p.row }" data-testid="lineage-node"
                  :title="reason(p) ? `${p.title}\nAI：${reason(p)}` : p.title"
                  @mouseenter="emit('hover', p.row)" @mouseleave="emit('hover', null)" @focus="emit('hover', p.row)" @blur="emit('hover', null)" @click="emit('pick', p.row)">
            <span class="lm-t">{{ p.title }}</span>
            <span class="lm-m num">{{ yearOf(p) }}・{{ gap(p.v1_ts, seed.v1_ts) }}<span v-if="hasEv(p)" class="lm-ev" title="OpenAlex 有引用關係">✓ 引用</span></span>
          </button>
          <div v-if="!by[s.key].length" class="lm-empty">{{ s.empty }}</div>
        </div>
      </template>
    </div>

    <div v-if="by.same_problem.length" class="lm-same" :style="{ '--c': 'var(--rel-same)' }" data-testid="lineage-same_problem">
      <div class="lm-h"><i></i>同問題・不同方法<span class="num">{{ by.same_problem.length }}</span></div>
      <div class="lm-grid">
        <button v-for="p in by.same_problem" :key="p.row" type="button" class="lm-node" :class="{ hot: hot === p.row }" data-testid="lineage-node"
                :title="reason(p) ? `${p.title}\nAI：${reason(p)}` : p.title"
                @mouseenter="emit('hover', p.row)" @mouseleave="emit('hover', null)" @focus="emit('hover', p.row)" @blur="emit('hover', null)" @click="emit('pick', p.row)">
          <span class="lm-t">{{ p.title }}</span>
          <span class="lm-m num">{{ yearOf(p) }}・{{ gap(p.v1_ts, seed.v1_ts) }}<span v-if="hasEv(p)" class="lm-ev" title="OpenAlex 有引用關係">✓ 引用</span></span>
        </button>
      </div>
    </div>
  </section>
</template>
<style scoped>
.lm-top { align-items:flex-start; margin-bottom:12px }
.lm-flow { display:grid; grid-template-columns:minmax(0,1fr) 40px minmax(0,.8fr) 40px minmax(0,1fr); align-items:center; gap:0 }
.lm-col { display:flex; flex-direction:column; gap:6px; align-self:stretch; justify-content:center }
.lm-h { display:flex; align-items:center; gap:6px; font-size:12.5px; font-weight:700; color:var(--ink-2); margin-bottom:2px }
.lm-h i { width:9px; height:9px; border-radius:3px; background:var(--c); flex:none }
.lm-h .num { color:var(--mute); font-weight:400 }
.lm-arrow { display:grid; place-items:center; color:var(--mute) }
.lm-seed { border:1.5px solid var(--accent); background:var(--accent-soft); border-radius:10px; padding:10px 12px; text-align:center }
.lm-seed .eyebrow { color:var(--accent) }
.lm-seed .lm-t { font-weight:700; -webkit-line-clamp:3 }
.lm-seed .lm-m { justify-content:center }
.lm-node { display:block; width:100%; text-align:left; font:inherit; color:var(--ink); background:var(--surface); border:1px solid var(--line); border-left:3px solid var(--c); border-radius:8px; padding:6px 10px; cursor:pointer; transition:border-color .12s,background .12s }
.lm-node:hover, .lm-node.hot { border-color:var(--c); background:color-mix(in srgb,var(--c) 9%,var(--surface)) }
.lm-t { display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical; overflow:hidden; font-size:13px; line-height:1.4 }
.lm-m { display:flex; gap:8px; align-items:center; font-size:11.5px; color:var(--mute); margin-top:2px }
.lm-ev { color:var(--good); font-weight:600 }
.lm-empty { font-size:12.5px; color:var(--mute); padding:8px 10px; border:1px dashed var(--line-strong); border-radius:8px }
.lm-same { margin-top:14px; padding-top:12px; border-top:1px dashed var(--line) }
.lm-grid { display:grid; grid-template-columns:repeat(auto-fill,minmax(220px,1fr)); gap:6px }
@media (max-width:760px) {
  .lm-flow { grid-template-columns:1fr; gap:6px }
  .lm-arrow svg { transform:rotate(90deg) }
}
</style>
