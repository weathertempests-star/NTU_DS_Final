<script setup>
// 轉向解讀卡：標題 + 「舊重心 → 新重心」兩欄 + 延續；每點的引用編號可 hover／點擊（契約 C2）
import { computed } from 'vue'
const props = defineProps({
  data: { type: Object, required: true }, // /llm/shift 的回應
  active: [Number, String],               // 目前 hover 的論文 row
  titles: { type: Object, default: () => ({}) }, // row → 標題，給引用按鈕的提示
})
const emit = defineEmits(['hover', 'pick'])
const rows = computed(() => props.data.cited_rows ?? [])
const sides = computed(() => [
  { key: 'before', year: props.data.prev_year ?? (props.data.year != null ? props.data.year - 1 : ''), tag: '舊重心', points: props.data.before ?? [] },
  { key: 'after', year: props.data.year ?? '', tag: '新重心', points: props.data.after ?? [] },
])
const tip = (n) => props.titles[rows.value[n - 1]] ?? `引用 ${n}`
</script>
<template>
  <div class="shift-card">
    <p class="sc-head" data-testid="ai-headline">{{ data.headline }}</p>
    <div class="sc-cols">
      <template v-for="(s, si) in sides" :key="s.key">
        <div v-if="si" class="sc-arrow" aria-hidden="true">→</div>
        <section class="sc-side" :class="s.key" :data-testid="`ai-${s.key}`" :aria-label="`${s.year} ${s.tag}`">
          <div class="sc-yr"><b class="num">{{ s.year }}</b><span>{{ s.tag }}</span></div>
          <ul>
            <li v-for="(pt, i) in s.points" :key="i">{{ pt.point }}<button
              v-for="n in pt.cites" :key="n" class="cite" :class="{ on: rows[n - 1] != null && rows[n - 1] === active }" type="button"
              :aria-label="`引用 ${n}`" :title="tip(n)" @mouseenter="emit('hover', rows[n - 1])" @mouseleave="emit('hover', null)"
              @focus="emit('hover', rows[n - 1])" @blur="emit('hover', null)" @click="emit('pick', rows[n - 1])">{{ n }}</button></li>
          </ul>
        </section>
      </template>
    </div>
    <p v-for="(pt, i) in data.continuing ?? []" :key="i" class="sc-cont"><span class="sc-tag">延續</span>{{ pt.point }}<button
      v-for="n in pt.cites" :key="n" class="cite" :class="{ on: rows[n - 1] != null && rows[n - 1] === active }" type="button"
      :aria-label="`引用 ${n}`" :title="tip(n)" @mouseenter="emit('hover', rows[n - 1])" @mouseleave="emit('hover', null)"
      @focus="emit('hover', rows[n - 1])" @blur="emit('hover', null)" @click="emit('pick', rows[n - 1])">{{ n }}</button></p>
  </div>
</template>
<style scoped>
.shift-card { margin-top:8px }
.sc-head { font-size:17px; font-weight:800; line-height:1.4; margin:2px 0 12px; text-wrap:balance }
.sc-cols { display:grid; grid-template-columns:minmax(0,1fr) auto minmax(0,1fr); gap:8px; align-items:stretch }
.sc-side { border:1px solid var(--line); border-radius:var(--radius); padding:9px 12px 10px; background:var(--surface-2) }
.sc-side.after { border-color:var(--accent-line); background:var(--accent-soft) }
.sc-side.after .cite:not(:hover):not(.on) { background:var(--surface) }
.sc-yr { display:flex; align-items:baseline; gap:6px; font-size:12px; color:var(--mute); margin-bottom:4px }
.sc-yr b { font-size:14px; color:var(--ink) }
.sc-side ul { margin:0; padding-left:16px; font-size:14px; line-height:1.6 }
.sc-side li + li { margin-top:5px }
.sc-arrow { align-self:center; color:var(--mute); font-size:18px }
.sc-cont { margin:10px 0 0; font-size:14px; color:var(--ink-2) }
.sc-tag { font-size:12px; font-weight:700; color:var(--mute); margin-right:8px }
.cite:first-of-type { margin-left:4px }
@media (max-width:420px) { .sc-cols { grid-template-columns:1fr } .sc-arrow { transform:rotate(90deg); justify-self:center } }
</style>
