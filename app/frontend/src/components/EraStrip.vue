<script setup>
// 時期條：放在長條圖上方，寬度依年份數與圖表的年份軸對齊；每段最多 2 個詞（契約 C1 的 eras）
import { computed } from 'vue'
const props = defineProps({
  eras: { type: Array, required: true }, // [{from, to, n, label, vs_prev, abstract_terms?}]，已裁到目前顯示的年份
  total: { type: Number, required: true }, // 目前顯示的年份數
  first: Number, // 資料的第一年，用來把第一段寫成「≤2014」
  left: { type: Number, default: 0 },
  right: { type: Number, default: 0 },
})
const emit = defineEmits(['pick'])
const words = (a) => (a ?? []).slice(0, 2).join(' · ')
const segs = computed(() => props.eras.map((e, i) => {
  const span = e.from === e.to ? `${e.from}`
    : i === 0 && props.eras.length > 1 && e.from === props.first && e.n > 4 ? `≤${e.to}`
    : `${e.from}–${String(e.to).slice(2)}`
  const vp = e.vs_prev
  const diff = vp ? [(vp.down ?? []).length ? '↓ ' + words(vp.down) : '', (vp.up ?? []).length ? '↑ ' + words(vp.up) : ''].filter(Boolean).join(' → ') : ''
  const tip = `${e.from}–${e.to}：${words(e.label) || '—'}` + (diff ? `\n相對前一時期：${diff}` : '') + (props.eras.length > 1 ? '\n點選以比較相鄰時期' : '')
  return { ...e, span, tip, width: (e.n / props.total) * 100 }
}))
</script>
<template>
  <div class="era-strip" data-testid="era-strip" role="group" aria-label="時期" :style="{ '--l': left + 'px', '--r': right + 'px' }">
    <button v-for="(s, i) in segs" :key="s.from" type="button" class="era" :class="{ alt: i % 2 }" :style="{ '--w': s.width + '%' }"
            :title="s.tip" :aria-label="s.tip" @click="emit('pick', i)">
      <span class="era-y num">{{ s.span }}</span>
      <span class="era-l"><template v-for="(w, wi) in (s.label ?? []).slice(0, 2)" :key="w"><template v-if="wi"> · </template><span :class="{ 'from-abs': (s.abstract_terms ?? []).includes(w) }">{{ w }}</span></template></span>
    </button>
  </div>
</template>
<style scoped>
.era-strip { display:flex; margin:12px var(--r) 0 var(--l); border-bottom:1px solid var(--line-strong) }
.era { flex:none; width:var(--w); min-width:0; display:flex; flex-direction:column; align-items:flex-start; gap:0; padding:3px 6px 4px; border:0; border-left:1px solid var(--line-strong); background:transparent; color:var(--ink-2); text-align:left; line-height:1.35 }
.era:first-child { border-left-color:transparent }
.era.alt { background:color-mix(in srgb,var(--line-strong) 28%,transparent) }
.era:hover { background:var(--accent-soft) }
.era-y { font-size:12px; color:var(--mute); max-width:100%; overflow:hidden; text-overflow:ellipsis; white-space:nowrap }
/* 窄的時期（例如 cs.CL 2015–18 只佔 4/29 年）一行放不下兩個詞時換到第二行，最多兩行 */
.era-l { font-size:12.5px; font-weight:700; color:var(--ink); max-width:100%; overflow:hidden; display:-webkit-box; -webkit-box-orient:vertical; -webkit-line-clamp:2; line-clamp:2 }
/* 與下方的年份一樣，放不下時改成可橫向捲動的一列，不再與長條對齊 */
@media (max-width:860px) { .era-strip { margin-left:0; margin-right:0; overflow-x:auto; scrollbar-width:thin } .era { flex:1 0 auto; width:auto; max-width:190px } .era-l { white-space:nowrap; display:block; text-overflow:ellipsis } }
</style>
